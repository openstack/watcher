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
#

from oslo_log import log
from oslo_utils import timeutils

from watcher._i18n import _
from watcher.common import exception
from watcher.decision_engine.model import element
from watcher.decision_engine.strategy.strategies import base


LOG = log.getLogger(__name__)

INSTANCE = "instance"
VOLUME = "volume"
ACTIVE = "active"
PAUSED = 'paused'
STOPPED = "stopped"
AVAILABLE = "available"
IN_USE = "in-use"


class ZoneMigration(base.ZoneMigrationBaseStrategy):
    """Zone migration using instance and volume migration

    This is zone migration strategy to migrate many instances and volumes
    efficiently with minimum downtime for hardware maintenance.
    """

    def __init__(self, config, osc=None):
        super().__init__(config, osc)

        self.live_count = 0
        self.planned_live_count = 0
        self.cold_count = 0
        self.planned_cold_count = 0
        self.volume_count = 0
        self.planned_volume_count = 0

    # TODO(sean-n-mooney) This is backward compatibility
    # for calling the swap code paths. Swap is now an alias
    # for migrate, we should clean this up in a future
    # cycle.
    @property
    def volume_update_count(self):
        return self.volume_count

    # same as above clean up later.
    @property
    def planned_volume_update_count(self):
        return self.planned_volume_count

    @classmethod
    def get_name(cls):
        return "zone_migration"

    @classmethod
    def get_display_name(cls):
        return _("Zone migration")

    @classmethod
    def get_translatable_display_name(cls):
        return "Zone migration"

    @classmethod
    def get_schema(cls):
        return {
            "properties": {
                "compute_nodes": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "src_node": {
                                "description": "Compute node from which"
                                " instances migrate",
                                "type": "string",
                            },
                            "dst_node": {
                                "description": "Compute node to which "
                                "instances migrate",
                                "type": "string",
                            },
                            "disable_source_services": {
                                "description": "Disable the compute service "
                                "of the source node before the migrations",
                                "type": "boolean",
                                "default": False,
                            },
                        },
                        "required": ["src_node"],
                        "additionalProperties": False,
                    },
                },
                "storage_pools": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "src_pool": {
                                "description": "Storage pool from which"
                                " volumes migrate",
                                "type": "string",
                            },
                            "dst_pool": {
                                "description": "Storage pool to which"
                                " volumes migrate",
                                "type": "string",
                            },
                            "src_type": {
                                "description": "Volume type from which"
                                " volumes migrate",
                                "type": "string",
                            },
                            "dst_type": {
                                "description": "Volume type to which"
                                " volumes migrate",
                                "type": "string",
                            },
                        },
                        "oneOf": [
                            {
                                "required": ["src_pool", "dst_pool"],
                                "not": {"required": ["dst_type"]},
                            },
                            {
                                "required": ["src_pool", "dst_type"],
                                "not": {"required": ["dst_pool"]},
                            },
                        ],
                        "additionalProperties": False,
                    },
                },
                "parallel_total": {
                    "description": "The number of actions to be run in"
                    " parallel in total. Use -1 for no limit.",
                    "type": "integer",
                    "minimum": -1,
                    "default": 6,
                },
                "parallel_per_node": {
                    "description": "The number of actions to be run in"
                    " parallel per compute node. Use -1 for no limit.",
                    "type": "integer",
                    "minimum": -1,
                    "default": 2,
                },
                "parallel_per_pool": {
                    "description": "The number of actions to be run in"
                    " parallel per storage host. Use -1 for no limit.",
                    "type": "integer",
                    "minimum": -1,
                    "default": 2,
                },
                "priority": {
                    "description": "List prioritizes instances and volumes",
                    "type": "object",
                    "properties": {
                        "project": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "compute_node": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "storage_pool": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "compute": {
                            "enum": [
                                "vcpu_num",
                                "mem_size",
                                "disk_size",
                                "created_at",
                            ]
                        },
                        "storage": {"enum": ["size", "created_at"]},
                    },
                    "additionalProperties": False,
                },
                "with_attached_volume": {
                    "description": "instance migrates just after attached"
                    " volumes or not",
                    "type": "boolean",
                    "default": False,
                },
            },
            "additionalProperties": False,
        }

    @property
    def migrate_compute_nodes(self):
        """Get compute nodes from input_parameters

        :returns: compute nodes
                  e.g. [{"src_node": "w012", "dst_node": "w022"},
                        {"src_node": "w013", "dst_node": "w023"}]
        """

        return self.input_parameters.get('compute_nodes')

    @property
    def migrate_storage_pools(self):
        """Get storage pools from input_parameters

        :returns: storage pools
                  e.g. [
                         {"src_pool": "src1@back1#pool1",
                          "dst_pool": "dst1@back1#pool1",
                          "src_type": "src1_type",
                          "dst_type": "dst1_type"},
                         {"src_pool": "src1@back2#pool1",
                          "dst_pool": "dst1@back2#pool1",
                          "src_type": "src1_type",
                          "dst_type": "dst1_type"}
                       ]
        """

        return self.input_parameters.get('storage_pools')

    @property
    def parallel_total(self):
        return self.input_parameters.get('parallel_total')

    @property
    def parallel_per_node(self):
        return self.input_parameters.get('parallel_per_node')

    @property
    def parallel_per_pool(self):
        return self.input_parameters.get('parallel_per_pool')

    @property
    def priority(self):
        """Get priority from input_parameters

        :returns: priority map
                  e.g.
                  {
                      "project": ["pj1"],
                      "compute_node": ["compute1", "compute2"],
                      "compute": ["vcpu_num"],
                      "storage_pool": ["pool1", "pool2"],
                      "storage": ["size", "created_at"]
                  }
        """

        return self.input_parameters.get('priority')

    @property
    def with_attached_volume(self):
        return self.input_parameters.get('with_attached_volume')

    def get_available_compute_nodes(self):
        default_node_scope = [
            element.ServiceState.ENABLED.value,
            element.ServiceState.DISABLED.value,
        ]
        return {
            uuid: cn
            for uuid, cn in self.compute_model.get_all_compute_nodes().items()
            if cn.state == element.ServiceState.ONLINE.value
            and cn.status in default_node_scope
        }

    def get_available_storage_nodes(self):
        default_node_scope = [
            element.ServiceState.ENABLED.value,
            element.ServiceState.DISABLED.value,
        ]
        return {
            uuid: cn
            for uuid, cn in self.storage_model.get_all_storage_nodes().items()
            if cn.state == element.ServiceState.ONLINE.value
            and cn.status in default_node_scope
        }

    def get_instances_by_node_name(self, node_name):
        try:
            node = self.compute_model.get_node_by_name(node_name)
        except exception.ComputeNodeNotFound:
            return []
        return [
            instance
            for instance in self.compute_model.get_node_instances(node)
            if not instance.watcher_exclude
        ]

    def pre_execute(self):
        self._pre_execute()
        LOG.debug(self.storage_model.to_string())

    def do_execute(self, audit=None):
        """Strategy execution phase"""
        filtered_targets = self.filtered_targets()
        self.set_migration_count(filtered_targets)

        total_limit = self.parallel_total
        per_node_limit = self.parallel_per_node
        per_pool_limit = self.parallel_per_pool
        action_counter = ActionCounter(
            total_limit, per_pool_limit, per_node_limit
        )

        instance_targets = filtered_targets.get(INSTANCE, [])

        self.disable_source_services(action_counter)

        if VOLUME in filtered_targets:
            self.volumes_migration(
                filtered_targets[VOLUME], action_counter, instance_targets
            )
        if INSTANCE in filtered_targets:
            self.instances_migration(instance_targets, action_counter)

        LOG.debug(
            "action total: %s, pools: %s, nodes %s ",
            action_counter.total_count,
            action_counter.per_pool_count,
            action_counter.per_node_count,
        )

    def post_execute(self):
        """Post-execution phase

        This can be used to compute the global efficacy
        """
        self.solution.set_efficacy_indicators(
            live_migrate_instance_count=self.live_count,
            planned_live_migrate_instance_count=self.planned_live_count,
            cold_migrate_instance_count=self.cold_count,
            planned_cold_migrate_instance_count=self.planned_cold_count,
            volume_migrate_count=self.volume_count,
            planned_volume_migrate_count=self.planned_volume_count,
            volume_update_count=self.volume_count,
            planned_volume_update_count=self.planned_volume_count,
        )

    def set_migration_count(self, targets):
        """Set migration count

        :param targets: dict of instance object and volume object list
                        keys of dict are instance and volume
        """
        for instance in targets.get('instance', []):
            if self.is_live(instance):
                self.live_count += 1
            elif self.is_cold(instance):
                self.cold_count += 1
        for volume in targets.get('volume', []):
            self.volume_count += 1

    def is_live(self, instance):
        state = instance.state
        return state == ACTIVE or state == PAUSED

    def is_cold(self, instance):
        state = instance.state
        return state == STOPPED

    def is_available(self, volume):
        return volume.status == AVAILABLE

    def is_in_use(self, volume):
        return volume.status == IN_USE

    def get_host_by_pool(self, pool):
        """Get host name from pool name

        Utility method to get host name from pool name
        which is formatted as host@backend#pool.

        :param pool: pool name
        :returns: host name
        """
        return pool.split('@')[0]

    def get_dst_node(self, src_node):
        """Get destination node from self.migration_compute_nodes

        :param src_node: compute node name
        :returns: destination node name
        """
        for node in self.migrate_compute_nodes:
            if node.get("src_node") == src_node:
                return node.get("dst_node")

    def get_dst_pool_and_type(self, src_pool, src_type):
        """Get destination pool and type from self.migration_storage_pools

        :param src_pool: storage pool name
        :param src_type: storage volume type
        :returns: set of storage dst pool name and dst volume type name, any
        of those values can be None if no match for it is found in the
        input_parameters
        """
        src_pool_type_inputs = []
        src_pool_inputs = []
        for pool in self.migrate_storage_pools:
            if pool.get("src_type") is None:
                src_pool_inputs.append(pool)
            else:
                src_pool_type_inputs.append(pool)

        pool_to_check = (src_pool, src_type)
        # First pass: prefer exact match (both src_pool and src_type)
        for pool in src_pool_type_inputs:
            user_pool = (pool.get("src_pool"), pool.get("src_type"))
            if pool_to_check == user_pool:
                return (pool.get("dst_pool"), pool.get("dst_type"))

        # Second pass: fall back to matching just src_pool
        for pool in src_pool_inputs:
            if pool.get("src_pool") == src_pool:
                return (pool.get("dst_pool"), pool.get("dst_type"))

        return (None, None)

    def volumes_migration(self, volumes, action_counter, instance_targets=[]):
        instance_target_ids = {instance.uuid for instance in instance_targets}
        for volume in volumes:
            if action_counter.is_total_max():
                LOG.debug('total reached limit')
                break

            pool = volume.host
            if action_counter.is_pool_max(pool):
                LOG.debug(
                    "%s has objects to be migrated, but it has"
                    " reached the limit of parallelization.",
                    pool,
                )
                continue

            src_type = volume.volume_type
            dst_pool, dst_type = self.get_dst_pool_and_type(pool, src_type)
            LOG.debug(src_type)
            LOG.debug("%s %s", dst_pool, dst_type)

            if dst_type is None or src_type == dst_type:
                if dst_pool is None:
                    type_msg = (
                        ""
                        if dst_type is None
                        else f"it already has type {dst_type} and "
                    )
                    LOG.info(
                        "volume %s will not be migrated because %s'dst_pool' "
                        "was not specified for src_pool %s",
                        volume.name,
                        type_msg,
                        pool,
                    )
                    continue
                self._volume_migrate(volume, dst_pool)
            else:
                self._volume_retype(volume, dst_type)

            action_counter.add_pool(pool)

            # if with_attached_volume is True, migrate instances attached
            # to the volumes, only if they are possible migration targets
            if self.with_attached_volume:
                instances = []
                for dic in volume.attachments:
                    server_id = dic.get('server_id')
                    if server_id not in instance_target_ids:
                        continue
                    try:
                        instances.append(
                            self.compute_model.get_instance_by_uuid(server_id)
                        )
                    except exception.InstanceNotFound:
                        LOG.warning(
                            "Instance %s attached to volume %s "
                            "not found in compute model, skipping",
                            server_id,
                            volume.uuid,
                        )
                self.instances_migration(instances, action_counter)

    def disable_source_services(self, action_counter):
        """Emit actions disabling the source compute services

        For every ``compute_nodes`` entry that sets
        ``disable_source_services``, emit one ``change_nova_service_state``
        action for its ``src_node`` before the migrations, so the scheduler
        does not refill the node mid-drain. The emitted actions are counted
        toward the total and per-node parallel limits. Nodes already
        disabled are skipped, and nodes named by more than one entry are
        disabled once.

        :param action_counter: ActionCounter of this execution
        """
        for node in self.migrate_compute_nodes or []:
            if not node.get("disable_source_services"):
                continue

            src_node_name = node.get("src_node")
            if src_node_name is None:
                continue

            try:
                src_node = self.compute_model.get_node_by_name(src_node_name)
            except exception.ComputeNodeNotFound:
                LOG.warning(
                    "Source node %s was not found in the compute model, "
                    "skipping the disable of its compute service",
                    src_node_name,
                )
                continue

            status = src_node.status
            if isinstance(status, element.ServiceState):
                status = status.value
            if status == element.ServiceState.DISABLED.value:
                LOG.debug(
                    "Compute service of %s is already disabled, skipping",
                    src_node_name,
                )
                continue

            if action_counter.is_total_max():
                LOG.debug('total reached limit')
                break

            if action_counter.is_node_max(src_node_name):
                LOG.debug(
                    "%s has objects to be migrated, but it has"
                    " reached the limit of parallelization.",
                    src_node_name,
                )
                continue

            parameters = {
                'state': element.ServiceState.DISABLED.value,
                'disabled_reason': self.MAINTENANCE_REASON,
                'resource_name': src_node.hostname,
            }
            self.solution.add_action(
                action_type=self.CHANGE_NOVA_SERVICE_STATE,
                resource_id=src_node.uuid,
                input_parameters=parameters,
            )
            action_counter.add_node(src_node_name)
            self.compute_model.update_node_status(
                src_node, element.ServiceState.DISABLED.value
            )

    def instances_migration(self, instances, action_counter):
        for instance in instances:
            if self._instance_migration_exists(instance.uuid):
                LOG.debug(
                    "A migration action for instance %s already exist",
                    instance.uuid,
                )
                continue
            src_node = instance.host

            if action_counter.is_total_max():
                LOG.debug('total reached limit')
                break

            if action_counter.is_node_max(src_node):
                LOG.debug(
                    "%s has objects to be migrated, but it has"
                    " reached the limit of parallelization.",
                    src_node,
                )
                continue

            dst_node = self.get_dst_node(src_node)
            if self.is_live(instance):
                self._live_migration(instance, src_node, dst_node)
            elif self.is_cold(instance):
                self._cold_migration(instance, src_node, dst_node)
            else:
                # An instance that cannot migrate must not consume a slot.
                continue

            action_counter.add_node(src_node)

    def _live_migration(self, instance, src_node, dst_node):
        parameters = {
            "migration_type": "live",
            "source_node": src_node,
            "resource_name": instance.name,
        }
        if dst_node:
            # if dst_node is None, do not add it to the parameters for the
            # migration action, and let Nova figure out the destination node
            parameters["destination_node"] = dst_node
        self.solution.add_action(
            action_type="migrate",
            resource_id=instance.uuid,
            input_parameters=parameters,
        )
        self.planned_live_count += 1

    def _cold_migration(self, instance, src_node, dst_node):
        parameters = {
            "migration_type": "cold",
            "source_node": src_node,
            "resource_name": instance.name,
        }
        if dst_node:
            # if dst_node is None, do not add it to the parameters for the
            # migration action, and let Nova figure out the destination node
            parameters["destination_node"] = dst_node
        self.solution.add_action(
            action_type="migrate",
            resource_id=instance.uuid,
            input_parameters=parameters,
        )
        self.planned_cold_count += 1

    def _instance_migration_exists(self, instance_id):
        for action in self.solution.actions:
            resource_id = action['input_parameters'].get('resource_id', None)
            if (
                action['action_type'] == 'migrate'
                and resource_id == instance_id
            ):
                return True
        return False

    def _volume_migrate(self, volume, dst_pool):
        parameters = {
            "migration_type": "migrate",
            "destination_node": dst_pool,
            "resource_name": volume.name,
        }
        self.solution.add_action(
            action_type="volume_migrate",
            resource_id=volume.uuid,
            input_parameters=parameters,
        )
        self.planned_volume_count += 1

    def _volume_retype(self, volume, dst_type):
        parameters = {
            "migration_type": "retype",
            "destination_type": dst_type,
            "resource_name": volume.name,
        }
        self.solution.add_action(
            action_type="volume_migrate",
            resource_id=volume.uuid,
            input_parameters=parameters,
        )
        self.planned_volume_count += 1

    def get_src_node_list(self):
        """Get src nodes from migrate_compute_nodes

        :returns: src node name list
        """
        if not self.migrate_compute_nodes:
            return None

        return [
            v
            for dic in self.migrate_compute_nodes
            for k, v in dic.items()
            if k == "src_node"
        ]

    def get_src_pool_list(self):
        """Get src pools from migrate_storage_pools

        :returns: src pool name list
        """

        return [
            v
            for dic in self.migrate_storage_pools
            for k, v in dic.items()
            if k == "src_pool"
        ]

    def get_instances(self):
        """Get migrate target instances

        :returns: instance list on src nodes and compute scope
        """

        src_node_list = self.get_src_node_list()

        if not src_node_list:
            return None
        instances = []
        for node_name in src_node_list:
            instances.extend(self.get_instances_by_node_name(node_name))

        return instances

    def get_volumes(self):
        """Get migrate target volumes

        :returns: volume list on src pools and storage scope
        """

        def _is_src_type(volume, src_type):
            return src_type is None or volume.volume_type == src_type

        target_volumes = []
        for volume in self.storage_model.get_all_volumes().values():
            pool_name = volume.host
            for migrate_input in self.migrate_storage_pools:
                src_pool = migrate_input["src_pool"]
                src_type = migrate_input.get("src_type")
                if pool_name == src_pool and _is_src_type(volume, src_type):
                    target_volumes.append(volume)
                    break

        return target_volumes

    def filtered_targets(self):
        """Filter targets

        prioritize instances and volumes based on priorities
        from input parameters.

        :returns: prioritized targets
        """
        result = {}

        if self.migrate_compute_nodes:
            result["instance"] = self.get_instances()

        if self.migrate_storage_pools:
            result["volume"] = self.get_volumes()

        if not self.priority:
            return result

        filter_actions = self.get_priority_filter_list()
        LOG.debug(filter_actions)

        # apply all filters set in input parameter
        for action in list(reversed(filter_actions)):
            LOG.debug(action)
            result = action.apply_filter(result)

        return result

    def get_priority_filter_list(self):
        """Get priority filters

        :returns: list of filter object with arguments in self.priority
        """

        filter_list = []
        priority_filter_map = self.get_priority_filter_map()

        for k, v in iter(self.priority.items()):
            if k in priority_filter_map:
                filter_list.append(priority_filter_map[k](v))

        return filter_list

    def get_priority_filter_map(self):
        """Get priority filter map

        :returns: filter map
                  key is the key in priority input parameters.
                  value is filter class for prioritizing.
        """

        return {
            "project": ProjectSortFilter,
            "compute_node": ComputeHostSortFilter,
            "storage_pool": StorageHostSortFilter,
            "compute": ComputeSpecSortFilter,
            "storage": StorageSpecSortFilter,
        }


class ActionCounter:
    """Manage the number of actions in parallel"""

    def __init__(self, total_limit=6, per_pool_limit=2, per_node_limit=2):
        """Initialize dict of host and the number of action

        :param total_limit: total number of actions
        :param per_pool_limit: the number of migrate actions per storage pool
        :param per_node_limit: the number of migrate actions per compute node
        """
        self.total_limit = total_limit
        self.per_pool_limit = per_pool_limit
        self.per_node_limit = per_node_limit
        self.per_pool_count = {}
        self.per_node_count = {}
        self.total_count = 0

    def add_pool(self, pool):
        """Increment the number of actions on host and total count

        :param pool: storage pool
        :returns: True if incremented, False otherwise
        """
        if pool not in self.per_pool_count:
            self.per_pool_count[pool] = 0

        if not self.is_total_max() and not self.is_pool_max(pool):
            self.per_pool_count[pool] += 1
            self.total_count += 1
            LOG.debug(
                "total: %s, per_pool: %s",
                self.total_count,
                self.per_pool_count,
            )
            return True
        return False

    def add_node(self, node):
        """Add the number of actions on node

        :param host: compute node
        :returns: True if action can be added, False otherwise
        """
        if node not in self.per_node_count:
            self.per_node_count[node] = 0

        if not self.is_total_max() and not self.is_node_max(node):
            self.per_node_count[node] += 1
            self.total_count += 1
            LOG.debug(
                "total: %s, per_node: %s",
                self.total_count,
                self.per_node_count,
            )
            return True
        return False

    def is_total_max(self):
        """Check if total count reached limit

        :returns: True if total count reached limit, False otherwise
        """
        if self.total_limit == -1:
            return False
        return self.total_count >= self.total_limit

    def is_pool_max(self, pool):
        """Check if per pool count reached limit

        :returns: True if count reached limit, False otherwise
        """
        if self.per_pool_limit == -1:
            return False
        if pool not in self.per_pool_count:
            self.per_pool_count[pool] = 0
        LOG.debug(
            "the number of parallel per pool %s is %s ",
            pool,
            self.per_pool_count[pool],
        )
        LOG.debug("per pool limit is %s", self.per_pool_limit)
        return self.per_pool_count[pool] >= self.per_pool_limit

    def is_node_max(self, node):
        """Check if per node count reached limit

        :returns: True if count reached limit, False otherwise
        """
        if self.per_node_limit == -1:
            return False
        if node not in self.per_node_count:
            self.per_node_count[node] = 0
        return self.per_node_count[node] >= self.per_node_limit


class BaseFilter:
    """Base class for Filter"""

    apply_targets = ('ALL',)

    def __init__(self, values=[], **kwargs):
        """initialization

        :param values: priority value
        """

        if not isinstance(values, list):
            values = [values]

        self.condition = values

    def apply_filter(self, targets):
        """apply filter to targets

        :param targets: dict of instance object and volume object list
                        keys of dict are instance and volume
        """

        if not targets:
            return {}

        for cond in list(reversed(self.condition)):
            for k, v in iter(targets.items()):
                if not self.is_allowed(k):
                    continue
                LOG.debug("filter:%s with the key: %s", cond, k)
                targets[k] = self.exec_filter(v, cond)

        LOG.debug(targets)
        return targets

    def is_allowed(self, key):
        return (key in self.apply_targets) or ('ALL' in self.apply_targets)

    def exec_filter(self, items, sort_key):
        """This is implemented by sub class"""
        return items


class SortMovingToFrontFilter(BaseFilter):
    """This is to move to front if a condition is True"""

    def exec_filter(self, items, sort_key):
        return self.sort_moving_to_front(items, sort_key, self.compare_func)

    def sort_moving_to_front(self, items, sort_key=None, compare_func=None):
        if not compare_func or not sort_key:
            return items

        for item in list(reversed(items)):
            if compare_func(item, sort_key):
                items.remove(item)
                items.insert(0, item)
        return items

    def compare_func(self, item, sort_key):
        return True


class ProjectSortFilter(SortMovingToFrontFilter):
    """ComputeHostSortFilter"""

    apply_targets = ('instance', 'volume')

    def __init__(self, values=[], **kwargs):
        super().__init__(values, **kwargs)

    def compare_func(self, item, sort_key):
        """Compare project id of item with sort_key

        :param item: instance object or volume object
        :param sort_key: project id
        :returns: true: project id of item equals sort_key
                  false: otherwise
        """

        project_id = self.get_project_id(item)
        LOG.debug("project_id: %s, sort_key: %s", project_id, sort_key)
        return project_id == sort_key

    def get_project_id(self, item):
        """get project id of item

        :param item: instance object or volume object
        :returns: project id
        """

        if isinstance(item, (element.Volume, element.Instance)):
            return item.project_id


class ComputeHostSortFilter(SortMovingToFrontFilter):
    """ComputeHostSortFilter"""

    apply_targets = ('instance',)

    def __init__(self, values=[], **kwargs):
        super().__init__(values, **kwargs)

    def compare_func(self, item, sort_key):
        """Compare compute name of item with sort_key

        :param item: instance object
        :param sort_key: compute host name
        :returns: true: compute name on where instance host equals sort_key
                  false: otherwise
        """
        host = self.get_host(item)
        LOG.debug("host: %s, sort_key: %s", host, sort_key)
        return host == sort_key

    def get_host(self, item):
        """get hostname on which item is

        :param item: instance object
        :returns: hostname on which item is
        """

        return item.host if item.host else None


class StorageHostSortFilter(SortMovingToFrontFilter):
    """StoragehostSortFilter"""

    apply_targets = ('volume',)

    def compare_func(self, item, sort_key):
        """Compare pool name of item with sort_key

        :param item: volume object
        :param sort_key: storage pool name
        :returns: true: pool name on where instance.host equals sort_key
                  false: otherwise
        """

        host = self.get_host(item)
        LOG.debug("host: %s, sort_key: %s", host, sort_key)
        return host == sort_key

    def get_host(self, item):
        return item.host


class ComputeSpecSortFilter(BaseFilter):
    """ComputeSpecSortFilter"""

    apply_targets = ('instance',)
    accept_keys = ['vcpu_num', 'mem_size', 'disk_size', 'created_at']

    def __init__(self, values=[], **kwargs):
        super().__init__(values, **kwargs)

    def exec_filter(self, items, sort_key):
        result = items

        if sort_key not in self.accept_keys:
            LOG.warning("Invalid key is specified: %s", sort_key)
        else:
            result = self.get_sorted_items(items, sort_key)

        return result

    def get_sorted_items(self, items, sort_key):
        """Sort items by sort_key

        :param items: instances
        :param sort_key: sort_key
        :returns: items sorted by sort_key
        """

        result = items

        if sort_key == 'mem_size':
            result = sorted(
                items, key=lambda x: float(self.get_mem_size(x)), reverse=True
            )
        elif sort_key == 'vcpu_num':
            result = sorted(
                items, key=lambda x: float(self.get_vcpu_num(x)), reverse=True
            )
        elif sort_key == 'disk_size':
            result = sorted(
                items, key=lambda x: float(self.get_disk_size(x)), reverse=True
            )
        elif sort_key == 'created_at':
            result = sorted(items, key=lambda x: x.created, reverse=False)

        return result

    def get_mem_size(self, item):
        """Get memory size of item

        :param item: instance
        :returns: memory size of item
        """

        return item.memory

    def get_vcpu_num(self, item):
        """Get vcpu number of item

        :param item: instance
        :returns: vcpu number of item
        """

        return item.vcpus

    def get_disk_size(self, item):
        """Get disk size of item

        :param item: instance
        :returns: disk size of item
        """

        return item.disk


class StorageSpecSortFilter(BaseFilter):
    """StorageSpecSortFilter"""

    apply_targets = ('volume',)
    accept_keys = ['size', 'created_at']

    def exec_filter(self, items, sort_key):
        result = items

        if sort_key not in self.accept_keys:
            LOG.warning("Invalid key is specified: %s", sort_key)
            return result

        if sort_key == 'created_at':
            result = sorted(
                items,
                key=lambda x: timeutils.parse_isotime(getattr(x, sort_key)),
                reverse=False,
            )
        else:
            result = sorted(
                items, key=lambda x: float(getattr(x, sort_key)), reverse=True
            )
        LOG.debug(result)
        return result
