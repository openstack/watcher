# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or
# implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from watcher.common import cinder_helper
from watcher.common import exception
from watcher.decision_engine.model import element
from watcher.decision_engine.scope import base


class StorageScope(base.BaseScope):
    """Storage Audit Scope Handler"""

    def __init__(self, scope, config):
        super().__init__(scope, config)
        self.wrapper = cinder_helper.CinderHelper()

    def _collect_vtype(self, rule_vol_types, used_vol_types):
        """Add the volume type names of a volume_types rule

        :param rule_vol_types: the volume types listed in the
            volume_types rule of the audit scope, as dicts with a 'name'
            key.
        :param used_vol_types: the set of volume type names collected
            across the volume_types rules. The names of the rule are added
            to it. A single '*' in any rule selects all volume types.
        """
        vt_names = [volume_type['name'] for volume_type in rule_vol_types]
        if '*' in vt_names and len(vt_names) > 1:
            raise exception.WildcardCharacterIsUsed(resource="volume_types")
        used_vol_types.update(vt_names)

    def _collect_zones(self, availability_zones, allowed_nodes):
        service_list = self.wrapper.get_storage_node_list()
        zone_names = [zone['name'] for zone in availability_zones]
        include_all_nodes = False
        if '*' in zone_names:
            if len(zone_names) == 1:
                include_all_nodes = True
            else:
                raise exception.WildcardCharacterIsUsed(
                    resource="availability zones"
                )
        for service in service_list:
            if service.availability_zone in zone_names or include_all_nodes:
                allowed_nodes.append(service.host)

    def exclude_resources(self, resources, **kwargs):
        pools_to_exclude = kwargs.get('pools')
        volumes_to_exclude = kwargs.get('volumes')
        projects_to_exclude = kwargs.get('projects')

        for resource in resources:
            # One exclude entry may contain more than one key. Apply each
            # key instead of stopping at the first match.
            if 'storage_pools' in resource:
                pools_to_exclude.extend(
                    [
                        storage_pool['name']
                        for storage_pool in resource['storage_pools']
                    ]
                )

            if 'volumes' in resource:
                volumes_to_exclude.extend(
                    [volume['uuid'] for volume in resource['volumes']]
                )

            if 'projects' in resource:
                projects_to_exclude.extend(
                    [project['uuid'] for project in resource['projects']]
                )

    def exclude_pools(self, pools_to_exclude, cluster_model):
        for pool_name in pools_to_exclude:
            pool = cluster_model.get_pool_by_pool_name(pool_name)
            volumes = cluster_model.get_pool_volumes(pool)
            for volume in volumes:
                cluster_model.remove_volume(volume)
            cluster_model.remove_pool(pool)

    def exclude_volumes(self, volumes_to_exclude, cluster_model):
        for volume_uuid in volumes_to_exclude:
            volume = cluster_model.get_volume_by_uuid(volume_uuid)
            cluster_model.remove_volume(volume)

    def exclude_projects(self, projects_to_exclude, cluster_model):
        all_volumes = cluster_model.get_all_volumes()
        for volume_uuid in all_volumes:
            volume = all_volumes.get(volume_uuid)
            if volume.project_id in projects_to_exclude:
                cluster_model.remove_volume(volume)

    def remove_nodes_from_model(self, nodes_to_remove, cluster_model):
        for hostname in nodes_to_remove:
            node = cluster_model.get_node_by_name(hostname)
            pools = cluster_model.get_node_pools(node)
            for pool in pools:
                volumes = cluster_model.get_pool_volumes(pool)
                for volume in volumes:
                    cluster_model.remove_volume(volume)
                cluster_model.remove_pool(pool)
            cluster_model.remove_node(node)

    def remove_unmapped_resources(self, cluster_model):
        """Remove the pools and volumes not mapped to any storage node"""
        pools = [
            attr
            for name, attr in cluster_model.nodes(data='attr')
            if isinstance(attr, element.Pool)
        ]
        for pool in pools:
            if not any(cluster_model.successors(pool.name)):
                for volume in cluster_model.get_pool_volumes(pool):
                    cluster_model.remove_volume(volume)
                cluster_model.remove_pool(pool)
        for volume in list(cluster_model.get_all_volumes().values()):
            if not any(cluster_model.successors(volume.uuid)):
                cluster_model.remove_volume(volume)

    def remove_other_volume_types(self, vtype_names, cluster_model):
        """Remove the volumes whose type is not selected by the scope"""
        for volume in list(cluster_model.get_all_volumes().values()):
            if volume.get('volume_type', None) not in vtype_names:
                cluster_model.remove_volume(volume)

    def get_scoped_model(self, cluster_model):
        """Leave only nodes, pools and volumes proposed in the audit scope"""
        if cluster_model is None:
            return None

        # A stale model is empty and cannot be scoped. Return it unchanged
        # so consumers can detect the stale state and fail with
        # ClusterStateStale instead of ClusterStateNotDefined.
        if cluster_model.stale:
            return cluster_model

        allowed_nodes = []
        # None while no volume_types rule is found. A volume_types rule
        # keeps every node and pool, as a volume type is not tied to a
        # single backend, and restricts the volumes to the selected types.
        vtype_names = None
        volumes_to_exclude = []
        projects_to_exclude = []
        pools_to_exclude = []

        model_hosts = list(cluster_model.get_all_storage_nodes().keys())

        storage_scope = []
        # True once an availability_zones rule is found. Such rules restrict
        # the model to the nodes they match, even when they match no node at
        # all.
        has_node_filter = False

        for scope in self.scope:
            storage_scope = scope.get('storage')
            if storage_scope:
                break

        if not storage_scope:
            return cluster_model

        for rule in storage_scope:
            # One scope entry may contain more than one key. Apply each
            # key instead of stopping at the first match.
            if 'volume_types' in rule:
                if vtype_names is None:
                    vtype_names = set()
                self._collect_vtype(rule['volume_types'], vtype_names)
            if 'availability_zones' in rule:
                has_node_filter = True
                self._collect_zones(rule['availability_zones'], allowed_nodes)
            if 'exclude' in rule:
                self.exclude_resources(
                    rule['exclude'],
                    pools=pools_to_exclude,
                    volumes=volumes_to_exclude,
                    projects=projects_to_exclude,
                )

        # Apply the explicit exclusions first, as the node filter below may
        # also remove the excluded pools and volumes from the model.
        self.exclude_pools(pools_to_exclude, cluster_model)
        self.exclude_volumes(volumes_to_exclude, cluster_model)
        self.exclude_projects(projects_to_exclude, cluster_model)

        if has_node_filter:
            nodes_to_remove = set(model_hosts) - set(allowed_nodes)
            self.remove_nodes_from_model(nodes_to_remove, cluster_model)
            # Pools and volumes that are not mapped to any storage node do not
            # belong to any of the allowed nodes either.
            self.remove_unmapped_resources(cluster_model)

        # An explicit empty list matches no volumes, and '*' keeps the
        # volumes of every type.
        if vtype_names is not None and '*' not in vtype_names:
            self.remove_other_volume_types(vtype_names, cluster_model)

        return cluster_model
