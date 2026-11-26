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

import collections

from unittest import mock

from watcher.common import exception
from watcher.common import utils
from watcher.decision_engine.model import element
from watcher.decision_engine.strategy import strategies
from watcher.decision_engine.strategy.strategies.zone_migration import (
    ActionCounter,
)
from watcher.tests.unit.common import utils as test_utils
from watcher.tests.unit.decision_engine.model import faker_cluster_state
from watcher.tests.unit.decision_engine.strategy.strategies.test_base import (
    TestBaseStrategy,
)


volume_uuid_mapping = faker_cluster_state.volume_uuid_mapping


class TestZoneMigration(
    test_utils.CinderResourcesMixin,
    test_utils.NovaResourcesMixin,
    TestBaseStrategy,
):
    def setUp(self):
        super().setUp()

        # fake storage cluster
        self.fake_s_cluster = faker_cluster_state.FakerStorageModelCollector()

        p_s_model = mock.patch.object(
            strategies.ZoneMigration,
            "storage_model",
            new_callable=mock.PropertyMock,
        )
        self.m_s_model = p_s_model.start()
        self.addCleanup(p_s_model.stop)

        # Fake Model content:
        # hostname_0 has instance_0 and instance_1
        # hostname_1 has instance_2
        # hostname_2 has instance_3, instance_4 and instance_5
        # hostname_3 has instance_6
        # hostname_4 has instance_7
        # instance_8 - 34 are not mapped to any node
        model = self.fake_c_cluster.generate_scenario_1()
        self.m_c_model.return_value = model

        model = self.fake_s_cluster.generate_scenario_1()
        self.m_s_model.return_value = model

        self.input_parameters = {
            "storage_pools": [
                {
                    "src_pool": "src1@back1#pool1",
                    "dst_pool": "dst1@back1#pool1",
                    "src_type": "type1",
                    "dst_type": "type1",
                },
                {
                    "src_pool": "src2@back1#pool1",
                    "dst_pool": "dst2@back2#pool1",
                    "src_type": "type2",
                    "dst_type": "type3",
                },
            ],
            "compute_nodes": [
                {"src_node": "src1", "dst_node": "dst1"},
                {"src_node": "src2", "dst_node": "dst2"},
            ],
            "parallel_per_node": 2,
            "parallel_per_pool": 2,
            "parallel_total": 6,
            "with_attached_volume": False,
        }

        self.strategy = strategies.ZoneMigration(config=mock.Mock())
        self.strategy.input_parameters = self.input_parameters

    def add_volume_to_model(self, **kwargs):
        host = kwargs.get('host', 'fake@back#pool')
        volume = element.Volume(
            uuid=kwargs.get('uuid', utils.generate_uuid()),
            name=kwargs.get('name', 'fake_name'),
            size=kwargs.get('size', 1),
            status=kwargs.get('status', 'available'),
            attachments=kwargs.get('attachments', []),
            multiattach='false',
            snapshot_id='',
            project_id=kwargs.get(
                'project_id', '91FFFE30-78A0-4152-ACD2-8310FF274DC9'
            ),
            metadata='{}',
            bootable='false',
            volume_type=kwargs.get('volume_type', 'type1'),
            created_at=kwargs.get('created_at', '1977-01-01T00:00:00'),
            host=host,
        )
        model = self.strategy.storage_model
        model.add_volume(volume)
        try:
            pool = model.get_pool_by_pool_name(host)
        except exception.PoolNotFound:
            pool = element.Pool(
                name=host,
                total_volumes=1,
                total_capacity_gb=500,
                free_capacity_gb=420,
                provisioned_capacity_gb=80,
                allocated_capacity_gb=80,
                virtual_free=420,
            )
            model.add_pool(pool)
        node_name = host.split('#')[0]
        try:
            node = model.get_node_by_name(node_name)
            if volume.volume_type not in node.volume_type:
                node.volume_type.append(volume.volume_type)
        except exception.StorageNodeNotFound:
            node = element.StorageNode(
                host=node_name,
                zone='zone',
                status='enabled',
                state='up',
                volume_type=[volume.volume_type],
            )
            model.add_node(node)
            model.map_pool(pool, node)
        model.map_volume(volume, pool)
        pool.total_volumes = len(model.get_pool_volumes(pool))
        return volume

    def test_get_src_node_list(self):
        instances = self.strategy.get_src_node_list()
        self.assertEqual(sorted(instances), sorted(["src1", "src2"]))

    def test_get_instances(self):
        input_parameters = {
            "compute_nodes": [
                {"src_node": "hostname_0", "dst_node": "hostname_1"},
                {"src_node": "hostname_2", "dst_node": "hostname_3"},
            ]
        }

        self.strategy.input_parameters = input_parameters
        instances = self.strategy.get_instances()

        instance0 = self.strategy.compute_model.get_instance_by_uuid(
            "d000ef1f-dc19-4982-9383-087498bfde03"
        )
        instance1 = self.strategy.compute_model.get_instance_by_uuid(
            "d010ef1f-dc19-4982-9383-087498bfde03"
        )
        instance2 = self.strategy.compute_model.get_instance_by_uuid(
            "d020ef1f-dc19-4982-9383-087498bfde03"
        )
        instance3 = self.strategy.compute_model.get_instance_by_uuid(
            "d030ef1f-dc19-4982-9383-087498bfde03"
        )
        instance4 = self.strategy.compute_model.get_instance_by_uuid(
            "d040ef1f-dc19-4982-9383-087498bfde03"
        )
        instance5 = self.strategy.compute_model.get_instance_by_uuid(
            "d050ef1f-dc19-4982-9383-087498bfde03"
        )
        instance6 = self.strategy.compute_model.get_instance_by_uuid(
            "d060ef1f-dc19-4982-9383-087498bfde03"
        )
        instance7 = self.strategy.compute_model.get_instance_by_uuid(
            "d070ef1f-dc19-4982-9383-087498bfde03"
        )
        instance8 = self.strategy.compute_model.get_instance_by_uuid(
            "d080ef1f-dc19-4982-9383-087498bfde03"
        )
        instance9 = self.strategy.compute_model.get_instance_by_uuid(
            "d090ef1f-dc19-4982-9383-087498bfde03"
        )

        self.assertEqual(len(instances), 5)
        self.assertIn(instance0, instances)
        self.assertIn(instance1, instances)
        self.assertNotIn(instance2, instances)
        self.assertIn(instance3, instances)
        self.assertIn(instance4, instances)
        self.assertIn(instance5, instances)
        self.assertNotIn(instance6, instances)
        self.assertNotIn(instance7, instances)
        self.assertNotIn(instance8, instances)
        self.assertNotIn(instance9, instances)

    def test_get_instances_with_excluded_instance(self):
        # Instances flagged by the audit scope (watcher_exclude) must not be
        # returned as migration targets. See LP#2154805.
        input_parameters = {
            "compute_nodes": [
                {"src_node": "hostname_0", "dst_node": "hostname_1"}
            ]
        }
        self.strategy.input_parameters = input_parameters

        instance0 = self.strategy.compute_model.get_instance_by_uuid(
            "d000ef1f-dc19-4982-9383-087498bfde03"
        )
        instance1 = self.strategy.compute_model.get_instance_by_uuid(
            "d010ef1f-dc19-4982-9383-087498bfde03"
        )
        instance0.watcher_exclude = True

        instances = self.strategy.get_instances()

        self.assertNotIn(instance0, instances)
        self.assertIn(instance1, instances)

    def test_get_instances_with_instance_not_found(self):
        # The src_node is not in the model, we expect it
        # to return an empty list

        input_parameters = {
            "compute_nodes": [
                {"src_node": "hostname_10", "dst_node": "hostname_1"}
            ]
        }
        self.strategy.input_parameters = input_parameters
        instances = self.strategy.get_instances()

        self.assertEqual([], instances)

    def test_get_volumes_with_volume_not_found(self):
        # Volume on a pool that is not in the migration parameters
        self.add_volume_to_model(host="src3@back3#pool1", name="volume_1")

        volumes = self.strategy.get_volumes()
        self.assertEqual([], volumes)

    def test_get_volumes(self):
        volume_on_src1 = self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        volume_on_src2 = self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            name="volume_2",
        )
        volume_on_src3 = self.add_volume_to_model(
            host="src3@back2#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
        )

        volumes = self.strategy.get_volumes()

        # src1 is in instances
        # src2,src3 is not in instances
        self.assertIn(volume_on_src1, volumes)
        self.assertNotIn(volume_on_src2, volumes)
        self.assertNotIn(volume_on_src3, volumes)

    def test_get_volumes_no_src_type(self):
        volume_on_src1 = self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        volume_on_src2 = self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            name="volume_2",
        )
        volume_on_src3 = self.add_volume_to_model(
            host="src3@back2#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
        )
        self.input_parameters["storage_pools"] = [
            {
                "src_pool": "src1@back1#pool1",
                "dst_pool": "dst1@back1#pool1",
                "dst_type": "type1",
            },
            {
                "src_pool": "src2@back1#pool1",
                "dst_pool": "dst2@back2#pool1",
                "dst_type": "type3",
            },
        ]

        volumes = self.strategy.get_volumes()

        # src1, src2 are in volumes
        # src3 is not in volumes
        self.assertIn(volume_on_src1, volumes)
        self.assertIn(volume_on_src2, volumes)
        self.assertNotIn(volume_on_src3, volumes)

    def test_get_volumes_different_types_different_pool(self):
        volume_on_src1 = self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        volume_on_src2 = self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            volume_type="type2",
            name="volume_2",
        )
        volume_on_src3 = self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
        )
        volume_on_src4 = self.add_volume_to_model(
            host="src2@back1#pool1", volume_type="type2", name="volume_0"
        )

        volumes = self.strategy.get_volumes()

        # src1 is in volumes since it has volume type "type1" and host
        # "src1@back1#pool1" which matches the default input parameters
        # for storage_pools
        # src4 is in volumes since it has volume type "type2" and host
        # "src2@back1#pool1" which matches the default input parameters
        # for storage_pools
        # src2 is not in volumes since it has volume type "type2" and host
        # "src2@back1#pool1" which does not match the default input parameters
        # for storage_pools
        # src3 is not in volumes since it has volume type "type1" and host
        # "src2@back1#pool1" which does not match the default input parameters
        # for storage_pools
        self.assertIn(volume_on_src1, volumes)
        self.assertIn(volume_on_src4, volumes)
        self.assertNotIn(volume_on_src3, volumes)
        self.assertNotIn(volume_on_src2, volumes)

    def test_get_volumes_different_types_same_pool(self):
        volume_on_src1 = self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        volume_on_src2 = self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            volume_type="type2",
            name="volume_2",
        )
        volume_on_src3 = self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
        )
        volume_on_src4 = self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_0"],
            volume_type="type3",
            name="volume_0",
        )

        volumes = self.strategy.get_volumes()

        # src1 is in volumes since it has volume type "type1" and host
        # "src1@back1#pool1" which
        # matches the default input parameters for storage_pools
        # src3 is in volumes since it has volume type "type1" and host
        # "src1@back1#pool1" which
        # matches the default input parameters for storage_pools
        # src2 is not in volumes since it has volume type "type2" and host
        # "src1@back1#pool1" which
        # does not match the default input parameters for storage_pools
        # src4 is not in volumes since it has volume type "type3" which
        # does not match the default input parameters for storage_pools
        self.assertIn(volume_on_src1, volumes)
        self.assertIn(volume_on_src3, volumes)
        self.assertNotIn(volume_on_src4, volumes)
        self.assertNotIn(volume_on_src2, volumes)

    def test_get_volumes_all_types_in_pool(self):
        volume_on_src1 = self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        volume_on_src2 = self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            volume_type="type2",
            name="volume_2",
        )
        volume_on_src3 = self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
        )
        volume_on_src4 = self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_0"],
            volume_type="type2",
            name="volume_4",
        )
        self.input_parameters["storage_pools"] = [
            {
                "src_pool": "src1@back1#pool1",
                "dst_pool": "dst1@back1#pool1",
                "src_type": "type1",
                "dst_type": "type1",
            },
            {
                "src_pool": "src1@back1#pool1",
                "dst_pool": "dst2@back2#pool1",
                "src_type": "type2",
                "dst_type": "type3",
            },
        ]

        volumes = self.strategy.get_volumes()

        # all volumes are selected since they match the src_pool and src_type
        # in the input parameters
        self.assertIn(volume_on_src1, volumes)
        self.assertIn(volume_on_src3, volumes)
        self.assertIn(volume_on_src4, volumes)
        self.assertIn(volume_on_src2, volumes)

    def test_get_volumes_type_in_all_pools(self):
        volume_on_src1 = self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        volume_on_src2 = self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            name="volume_2",
        )
        volume_on_src3 = self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
        )
        volume_on_src4 = self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_0"],
            name="volume_0",
        )
        self.input_parameters["storage_pools"] = [
            {
                "src_pool": "src1@back1#pool1",
                "dst_pool": "dst1@back1#pool1",
                "src_type": "type1",
                "dst_type": "type1",
            },
            {
                "src_pool": "src2@back1#pool1",
                "dst_pool": "dst2@back2#pool1",
                "src_type": "type1",
                "dst_type": "type3",
            },
        ]

        volumes = self.strategy.get_volumes()

        # all volumes are selected since they match the src_pool and src_type
        # in the input parameters
        self.assertIn(volume_on_src1, volumes)
        self.assertIn(volume_on_src3, volumes)
        self.assertIn(volume_on_src4, volumes)
        self.assertIn(volume_on_src2, volumes)

    def test_get_volumes_select_no_volumes(self):
        self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            volume_type="type2",
            name="volume_2",
        )
        self.add_volume_to_model(
            host="src3@back1#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
        )

        volumes = self.strategy.get_volumes()

        # no volumes are selected since none of the volumes match the src_pool
        # and src_type in the input parameters
        self.assertEqual(len(volumes), 0)

    def test_get_volumes_duplicated_input(self):
        volume_on_src1 = self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        volume_on_src2 = self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            name="volume_2",
        )
        volume_on_src3 = self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            volume_type="type2",
            name="volume_3",
        )
        volume_on_src4 = self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_0"],
            name="volume_4",
        )
        self.input_parameters["storage_pools"] = [
            {
                "src_pool": "src2@back1#pool1",
                "dst_pool": "dst1@back1#pool1",
                "src_type": "type1",
                "dst_type": "type1",
            },
            {
                "src_pool": "src2@back1#pool1",
                "dst_pool": "dst2@back2#pool1",
                "src_type": "type1",
                "dst_type": "type3",
            },
        ]

        volumes = self.strategy.get_volumes()

        # src4 is in volumes since it has volume type "type1" and host
        # "src2@back1#pool1" which matches the default input parameters for
        # storage_pools
        # src1, src2 are not in volumes since they are in host
        # "src1@back1#pool1" which does not match the test input parameters for
        # storage_pools
        # src3 is not in volumes since it has volume type "type2" which
        # does not match the test input parameters for storage_pools
        self.assertIn(volume_on_src4, volumes)
        self.assertNotIn(volume_on_src1, volumes)
        self.assertNotIn(volume_on_src2, volumes)
        self.assertNotIn(volume_on_src3, volumes)
        # only src4 is selected
        self.assertEqual(len(volumes), 1)

    # execute #

    def test_execute_live_migrate_instance(self):
        self.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "dst_node": "hostname_1"}
        ]

        solution = self.strategy.execute()

        migration_types = collections.Counter(
            [
                action.get('input_parameters')['migration_type']
                for action in solution.actions
            ]
        )
        self.assertEqual(2, migration_types.get("live", 0))
        global_efficacy_value = solution.global_efficacy[0].get('value', 0)
        self.assertEqual(100, global_efficacy_value)
        self.assertEqual(
            "live", solution.actions[0]['input_parameters']['migration_type']
        )
        self.assertEqual(
            "hostname_0",
            solution.actions[0]['input_parameters']['source_node'],
        )
        self.assertEqual(
            "hostname_1",
            solution.actions[0]['input_parameters'].get('destination_node'),
        )
        self.assertEqual(
            "live", solution.actions[1]['input_parameters']['migration_type']
        )
        self.assertEqual(
            "hostname_0",
            solution.actions[1]['input_parameters']['source_node'],
        )
        self.assertEqual(
            "hostname_1",
            solution.actions[1]['input_parameters'].get('destination_node'),
        )

    def test_execute_live_migrate_instance_no_dst_node(self):
        self.input_parameters["compute_nodes"] = [{"src_node": "hostname_0"}]
        solution = self.strategy.execute()
        self.assertEqual(2, len(solution.actions))
        self.assertEqual(
            "live", solution.actions[0]['input_parameters']['migration_type']
        )
        self.assertEqual(
            "hostname_0",
            solution.actions[0]['input_parameters']['source_node'],
        )
        self.assertIsNone(
            solution.actions[0]['input_parameters'].get('destination_node')
        )
        self.assertEqual(
            "live", solution.actions[1]['input_parameters']['migration_type']
        )
        self.assertEqual(
            "hostname_0",
            solution.actions[1]['input_parameters']['source_node'],
        )
        self.assertIsNone(
            solution.actions[1]['input_parameters'].get('destination_node')
        )

    def test_execute_disable_source_services(self):
        self.input_parameters["storage_pools"] = None
        self.input_parameters["compute_nodes"] = [
            {
                "src_node": "hostname_0",
                "dst_node": "hostname_1",
                "disable_source_services": True,
            }
        ]

        solution = self.strategy.execute()

        # the disable action counts toward the per-node parallel limit (2),
        # so only one of the two instances on hostname_0 migrates
        self.assertEqual(2, len(solution.actions))
        disable = solution.actions[0]
        src_node = self.strategy.compute_model.get_node_by_name("hostname_0")
        self.assertEqual("change_nova_service_state", disable['action_type'])
        self.assertEqual(
            src_node.uuid, disable['input_parameters']['resource_id']
        )
        self.assertEqual("disabled", disable['input_parameters']['state'])
        self.assertEqual(
            self.strategy.MAINTENANCE_REASON,
            disable['input_parameters']['disabled_reason'],
        )
        self.assertEqual(
            "hostname_0", disable['input_parameters']['resource_name']
        )
        self.assertEqual("migrate", solution.actions[1]['action_type'])

    def test_execute_disable_source_services_already_disabled(self):
        self.input_parameters["storage_pools"] = None
        self.input_parameters["compute_nodes"] = [
            {
                "src_node": "hostname_0",
                "dst_node": "hostname_1",
                "disable_source_services": True,
            }
        ]
        src_node = self.strategy.compute_model.get_node_by_name("hostname_0")
        src_node.status = element.ServiceState.DISABLED.value

        solution = self.strategy.execute()

        action_types = [action['action_type'] for action in solution.actions]
        self.assertEqual(["migrate", "migrate"], action_types)

    def test_execute_disable_source_services_duplicate_entry(self):
        # the same source node may be listed in more than one compute_nodes
        # entry; its service is disabled once and takes a single per-node
        # parallel slot, leaving room for one of its two instances
        self.input_parameters["storage_pools"] = None
        self.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "disable_source_services": True},
            {
                "src_node": "hostname_0",
                "dst_node": "hostname_1",
                "disable_source_services": True,
            },
        ]

        solution = self.strategy.execute()

        action_types = collections.Counter(
            [action['action_type'] for action in solution.actions]
        )
        self.assertEqual(1, action_types.get("change_nova_service_state"))
        self.assertEqual(1, action_types.get("migrate"))

    def test_execute_disable_source_services_updates_model_status(self):
        self.input_parameters["storage_pools"] = None
        self.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "disable_source_services": True}
        ]

        self.strategy.execute()

        src_node = self.strategy.compute_model.get_node_by_name("hostname_0")
        self.assertEqual(element.ServiceState.DISABLED.value, src_node.status)

    def test_execute_disable_source_services_duplicate_and_other_node(self):
        # the dedupe is per node: a second node named once is still disabled
        self.input_parameters["storage_pools"] = None
        self.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "disable_source_services": True},
            {"src_node": "hostname_0", "disable_source_services": True},
            {"src_node": "hostname_3", "disable_source_services": True},
        ]

        solution = self.strategy.execute()

        disables = [
            action
            for action in solution.actions
            if action['action_type'] == "change_nova_service_state"
        ]
        self.assertEqual(2, len(disables))
        self.assertEqual(
            {
                self.strategy.compute_model.get_node_by_name(
                    "hostname_0"
                ).uuid,
                self.strategy.compute_model.get_node_by_name(
                    "hostname_3"
                ).uuid,
            },
            {action['input_parameters']['resource_id'] for action in disables},
        )

    def test_execute_disable_source_services_node_not_found(self):
        self.input_parameters["storage_pools"] = None
        self.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_9", "disable_source_services": True}
        ]

        solution = self.strategy.execute()

        self.assertEqual(0, len(solution.actions))

    def test_execute_disable_source_services_parallel_per_node(self):
        # the disable action counts toward the per-node parallel limit,
        # so only one of the two instances on hostname_0 migrates
        self.input_parameters["storage_pools"] = None
        self.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "disable_source_services": True}
        ]
        self.input_parameters["parallel_per_node"] = 2

        solution = self.strategy.execute()

        action_types = collections.Counter(
            [action['action_type'] for action in solution.actions]
        )
        self.assertEqual(1, action_types.get("change_nova_service_state"))
        self.assertEqual(1, action_types.get("migrate"))

    def test_execute_disable_source_services_parallel_total(self):
        # the disable action counts toward the total parallel limit, so it
        # is the only emitted action when the total limit is 1
        self.input_parameters["storage_pools"] = None
        self.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "disable_source_services": True}
        ]
        self.input_parameters["parallel_total"] = 1

        solution = self.strategy.execute()

        self.assertEqual(1, len(solution.actions))
        self.assertEqual(
            "change_nova_service_state", solution.actions[0]['action_type']
        )

    def test_execute_cold_migrate_instance(self):
        self.strategy.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "dst_node": "hostname_1"},
            {"src_node": "hostname_3", "dst_node": "hostname_4"},
        ]
        solution = self.strategy.execute()

        migration_types = collections.Counter(
            [
                action.get('input_parameters')['migration_type']
                for action in solution.actions
            ]
        )
        self.assertEqual(1, migration_types.get("cold", 0))
        self.assertEqual(2, migration_types.get("live", 0))
        global_efficacy_value = solution.global_efficacy[1].get('value', 0)
        self.assertEqual(100, global_efficacy_value)

    def test_execute_migrate_volume(self):
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )

        solution = self.strategy.execute()

        migration_types = collections.Counter(
            [
                action.get('input_parameters')['migration_type']
                for action in solution.actions
            ]
        )
        self.assertEqual(1, migration_types.get("migrate", 0))
        global_efficacy_value = solution.global_efficacy[2].get('value', 0)
        self.assertEqual(100, global_efficacy_value)

    def test_execute_migrate_volume_no_dst_type(self):
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )

        self.input_parameters["storage_pools"] = [
            {
                "src_pool": "src1@back1#pool1",
                "src_type": "type1",
                "dst_pool": "dst1@back1#pool1",
            }
        ]

        solution = self.strategy.execute()

        migration_types = collections.Counter(
            [
                action.get('input_parameters')['migration_type']
                for action in solution.actions
            ]
        )
        self.assertEqual(1, migration_types.get("migrate", 0))
        global_efficacy_value = solution.global_efficacy[2].get('value', 0)
        self.assertEqual(100, global_efficacy_value)

    def test_execute_migrate_volume_no_dst_pool(self):
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        self.input_parameters["storage_pools"] = [
            {
                "src_pool": "src1@back1#pool1",
                "src_type": "type1",
                "dst_type": "type1",
            }
        ]
        solution = self.strategy.execute()
        # check that there are no volume migrations proposed, because the input
        # parameters do not have a dst_pool and dst_type==src_type
        self.assertEqual(len(solution.actions), 0)

    def test_execute_migrate_volume_dst_pool(self):
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        self.input_parameters["storage_pools"] = [
            {
                "src_pool": "src1@back1#pool1",
                "src_type": "type1",
                "dst_pool": "back2",
                "dst_type": "type1",
            }
        ]
        solution = self.strategy.execute()
        # check that there is one volume migration proposed
        migration_types = collections.Counter(
            [
                action.get('input_parameters')['migration_type']
                for action in solution.actions
            ]
        )
        self.assertEqual(1, migration_types.get("migrate", 0))
        global_efficacy_value = solution.global_efficacy[2].get('value', 0)
        self.assertEqual(100, global_efficacy_value)

    def test_execute_migrate_volume_no_compute_nodes(self):
        vol_attach = [{"server_id": "d010ef1f-dc19-4982-9383-087498bfde03"}]
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
            status="in-use",
            attachments=vol_attach,
        )
        self.input_parameters["storage_pools"] = [
            {
                "src_pool": "src1@back1#pool1",
                "dst_pool": "dst1@back1#pool1",
                "src_type": "type1",
                "dst_type": "type1",
            }
        ]
        self.input_parameters["compute_nodes"] = None
        self.input_parameters["with_attached_volume"] = True

        # check that the solution contains one volume migration and no
        # instance migration, once the bug is fixed
        solution = self.strategy.execute()
        self.assertEqual(len(solution.actions), 1)
        migration_types = collections.Counter(
            [
                action.get('input_parameters')['migration_type']
                for action in solution.actions
            ]
        )
        self.assertEqual(0, migration_types.get("live", 0))
        self.assertEqual(1, migration_types.get("migrate", 0))

    def test_execute_retype_volume(self):
        self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            volume_type="type2",
            name="volume_2",
        )

        solution = self.strategy.execute()

        migration_types = collections.Counter(
            [
                action.get('input_parameters')['migration_type']
                for action in solution.actions
            ]
        )
        self.assertEqual(1, migration_types.get("retype", 0))
        global_efficacy_value = solution.global_efficacy[2].get('value', 0)
        self.assertEqual(100, global_efficacy_value)

    def test_execute_swap_volume(self):
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
            status="in-use",
        )

        solution = self.strategy.execute()

        migration_types = collections.Counter(
            [
                action.get('input_parameters')['migration_type']
                for action in solution.actions
            ]
        )
        # watcher no longer implements swap. it is now an
        # alias for migrate.
        self.assertEqual(0, migration_types.get("swap", 0))
        self.assertEqual(1, migration_types.get("migrate", 1))
        global_efficacy_value = solution.global_efficacy[3].get('value', 0)
        self.assertEqual(100, global_efficacy_value)

    def test_execute_migrate_volumes_no_src_type(self):
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            name="volume_2",
        )
        self.add_volume_to_model(
            host="src3@back2#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
        )
        self.input_parameters["storage_pools"] = [
            {
                "src_pool": "src1@back1#pool1",
                "dst_pool": "dst1@back1#pool1",
                "dst_type": "type1",
            },
            {
                "src_pool": "src2@back1#pool1",
                "dst_pool": "dst2@back2#pool1",
                "dst_type": "type3",
            },
        ]

        solution = self.strategy.execute()

        self.assertEqual(2, len(solution.actions))
        migration_types = collections.Counter(
            [
                action.get('input_parameters')['migration_type']
                for action in solution.actions
            ]
        )
        self.assertEqual(1, migration_types.get("migrate", 0))
        self.assertEqual(1, migration_types.get("retype", 0))
        global_efficacy_value = solution.global_efficacy[2].get('value', 0)
        self.assertEqual(100, global_efficacy_value)

    def test_execute_migrate_volumes_different_types_different_pool(self):
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            volume_type="type2",
            name="volume_2",
        )
        self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
        )
        self.add_volume_to_model(
            host="src2@back1#pool1", volume_type="type2", name="volume_0"
        )

        solution = self.strategy.execute()

        self.assertEqual(2, len(solution.actions))
        migration_types = collections.Counter(
            [
                action.get('input_parameters')['migration_type']
                for action in solution.actions
            ]
        )
        self.assertEqual(1, migration_types.get("migrate", 0))
        self.assertEqual(1, migration_types.get("retype", 0))
        global_efficacy_value = solution.global_efficacy[2].get('value', 0)
        self.assertEqual(100, global_efficacy_value)

    def test_execute_migrate_volumes_different_types_same_pool(self):
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            volume_type="type2",
            name="volume_2",
        )
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
        )
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_0"],
            volume_type="type3",
            name="volume_0",
        )

        solution = self.strategy.execute()

        self.assertEqual(2, len(solution.actions))
        migration_types = collections.Counter(
            [
                action.get('input_parameters')['migration_type']
                for action in solution.actions
            ]
        )
        self.assertEqual(2, migration_types.get("migrate", 0))
        global_efficacy_value = solution.global_efficacy[2].get('value', 0)
        self.assertEqual(100, global_efficacy_value)

    def test_execute_migrate_volumes_all_types_in_pool(self):
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            volume_type="type2",
            name="volume_2",
        )
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
        )
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_0"],
            volume_type="type2",
            name="volume_4",
        )
        self.input_parameters["storage_pools"] = [
            {
                "src_pool": "src1@back1#pool1",
                "dst_pool": "dst1@back1#pool1",
                "src_type": "type1",
                "dst_type": "type1",
            },
            {
                "src_pool": "src1@back1#pool1",
                "dst_pool": "dst2@back2#pool1",
                "src_type": "type2",
                "dst_type": "type3",
            },
        ]
        solution = self.strategy.execute()

        self.assertEqual(2, len(solution.actions))
        migration_types = collections.Counter(
            [
                action.get('input_parameters')['migration_type']
                for action in solution.actions
            ]
        )
        self.assertEqual(1, migration_types.get("migrate", 0))
        self.assertEqual(1, migration_types.get("retype", 0))
        global_efficacy_value = solution.global_efficacy[2].get('value', 0)
        self.assertEqual(50, global_efficacy_value)

    def test_execute_migrate_volumes_type_in_all_pools(self):
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            name="volume_2",
        )
        self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
        )
        self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_0"],
            name="volume_0",
        )
        self.input_parameters["storage_pools"] = [
            {
                "src_pool": "src1@back1#pool1",
                "dst_pool": "dst1@back1#pool1",
                "src_type": "type1",
                "dst_type": "type1",
            },
            {
                "src_pool": "src2@back1#pool1",
                "dst_pool": "dst2@back2#pool1",
                "src_type": "type1",
                "dst_type": "type3",
            },
        ]
        solution = self.strategy.execute()

        self.assertEqual(4, len(solution.actions))
        migration_types = collections.Counter(
            [
                action.get('input_parameters')['migration_type']
                for action in solution.actions
            ]
        )
        self.assertEqual(2, migration_types.get("migrate", 0))
        self.assertEqual(2, migration_types.get("retype", 0))
        global_efficacy_value = solution.global_efficacy[2].get('value', 0)
        self.assertEqual(100, global_efficacy_value)

    def test_execute_migrate_volumes_select_no_volumes(self):
        self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            volume_type="type2",
            name="volume_2",
        )
        self.add_volume_to_model(
            host="src3@back1#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
        )
        solution = self.strategy.execute()
        self.assertEqual(0, len(solution.actions))

    def test_execute_live_migrate_instance_parallel(self):
        self.strategy.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "dst_node": "hostname_1"},
            {"src_node": "hostname_2", "dst_node": "hostname_3"},
        ]
        self.input_parameters["parallel_per_node"] = 4

        solution = self.strategy.execute()

        migration_types = collections.Counter(
            [
                action.get('input_parameters')['migration_type']
                for action in solution.actions
            ]
        )
        # We should have 5 live migrations, 2 from hostname_0 and 3
        # from hostname_2
        self.assertEqual(5, migration_types.get("live", 0))
        global_efficacy_value = solution.global_efficacy[0].get('value', 0)
        # global efficacy is 100 as we migrate 5/5 instances
        self.assertEqual(100, global_efficacy_value)

    def test_execute_parallel_per_node(self):
        self.strategy.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "dst_node": "hostname_1"},
            {"src_node": "hostname_2", "dst_node": "hostname_3"},
        ]
        self.input_parameters["parallel_per_node"] = 1

        solution = self.strategy.execute()

        migration_types = collections.Counter(
            [
                action.get('input_parameters')['migration_type']
                for action in solution.actions
            ]
        )
        # We should have 2 live migrations, 1 from from hostname_0 and 1
        # from hostname_2
        self.assertEqual(2, migration_types.get("live", 0))
        # global efficacy is 40 as we migrate 2/5 instances
        global_efficacy_value = solution.global_efficacy[0].get('value', 0)
        self.assertEqual(40.0, global_efficacy_value)

    def test_execute_migrate_volume_parallel(self):
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            name="volume_2",
        )

        solution = self.strategy.execute()

        migration_types = collections.Counter(
            [
                action.get('input_parameters')['migration_type']
                for action in solution.actions
            ]
        )
        self.assertEqual(2, migration_types.get("migrate", 0))
        global_efficacy_value = solution.global_efficacy[2].get('value', 0)
        self.assertEqual(100, global_efficacy_value)

    def test_execute_parallel_per_pool(self):
        self.input_parameters["parallel_per_pool"] = 1

        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            name="volume_2",
        )

        solution = self.strategy.execute()

        migration_types = collections.Counter(
            [
                action.get('input_parameters')['migration_type']
                for action in solution.actions
            ]
        )
        self.assertEqual(1, migration_types.get("migrate", 0))
        global_efficacy_value = solution.global_efficacy[2].get('value', 0)
        self.assertEqual(50.0, global_efficacy_value)

    def test_execute_parallel_total(self):
        self.input_parameters["parallel_total"] = 1
        self.input_parameters["parallel_per_pool"] = 1

        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            name="volume_2",
        )
        self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
        )

        solution = self.strategy.execute()

        migration_types = collections.Counter(
            [
                action.get('input_parameters')['migration_type']
                for action in solution.actions
            ]
        )
        self.assertEqual(1, migration_types.get("migrate", 0))

    def test_instances_migration_skips_unmigratable_instance(self):
        self.strategy.input_parameters = {
            "compute_nodes": [
                {"src_node": "hostname_0", "dst_node": "hostname_1"}
            ],
            "parallel_total": 1,
            "parallel_per_node": 4,
            "parallel_per_pool": 4,
            "storage_pools": [],
        }
        error_instance = mock.Mock(
            uuid="error-uuid",
            name="vm-error",
            host="hostname_0",
            state="error",
        )
        active_instance = mock.Mock(
            uuid="active-uuid",
            name="vm-active",
            host="hostname_0",
            state="active",
        )
        counter = ActionCounter(
            total_limit=1, per_pool_limit=4, per_node_limit=4
        )

        self.strategy.instances_migration(
            [error_instance, active_instance], counter
        )

        self.assertEqual(1, len(self.strategy.solution.actions))
        action = self.strategy.solution.actions[0]
        self.assertEqual(
            "active-uuid", action["input_parameters"]["resource_id"]
        )
        self.assertEqual(1, counter.total_count)

    def test_execute_parallel_per_node_unlimited(self):
        self.strategy.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "dst_node": "hostname_1"},
            {"src_node": "hostname_2", "dst_node": "hostname_3"},
        ]
        self.input_parameters["parallel_per_node"] = -1

        solution = self.strategy.execute()

        migration_types = collections.Counter(
            [
                action.get('input_parameters')['migration_type']
                for action in solution.actions
            ]
        )
        # All 5 instances should be migrated with no per-node limit
        # default is 2
        self.assertEqual(5, migration_types.get("live", 0))

    def test_execute_parallel_per_pool_unlimited(self):
        self.input_parameters["parallel_per_pool"] = -1

        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            name="volume_2",
        )
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
        )

        solution = self.strategy.execute()

        migration_types = collections.Counter(
            [
                action.get('input_parameters')['migration_type']
                for action in solution.actions
            ]
        )
        # All 3 volumes should be migrated with no per-pool limit
        # default is 2
        self.assertEqual(3, migration_types.get("migrate", 0))

    def test_execute_parallel_total_unlimited(self):
        # Set all parallel limits to -1 (unlimited) to verify that more than
        # the default total of 6 actions are generated.
        self.input_parameters["parallel_total"] = -1
        self.input_parameters["parallel_per_node"] = -1
        self.input_parameters["parallel_per_pool"] = -1
        # hostname_0 has 2 instances, hostname_2 has 3 instances: 5 migrations
        self.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "dst_node": "hostname_1"},
            {"src_node": "hostname_2", "dst_node": "hostname_3"},
        ]
        # 3 volume actions (2 migrate + 1 retype) → total 8, exceeds default 6
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
            volume_type="type1",
        )
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            name="volume_2",
            volume_type="type1",
        )
        self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
            volume_type="type2",
        )

        solution = self.strategy.execute()

        # All 8 actions should be created (5 instance + 3 volume), which
        # exceeds the default parallel_total of 6.
        volume_actions = [
            a for a in solution.actions if a['action_type'] == 'volume_migrate'
        ]
        instance_actions = [
            a for a in solution.actions if a['action_type'] == 'migrate'
        ]
        self.assertEqual(3, len(volume_actions))
        self.assertEqual(5, len(instance_actions))

    def test_execute_parallel_total_with_attached_volume(self):
        """parallel_total is respected when with_attached_volume is True.

        The volume action added to the solution must be counted by the
        action counter before the attached instance is considered for
        migration, otherwise the instance can take the last
        parallel_total slot and the plan ends up with parallel_total
        plus one actions. See LP#2192756.
        """
        self.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "dst_node": "hostname_1"}
        ]
        self.input_parameters["storage_pools"] = [
            {
                "src_pool": "src1@back1#pool1",
                "dst_pool": "dst1@back1#pool1",
                "src_type": "type1",
                "dst_type": "type1",
            }
        ]
        self.input_parameters["with_attached_volume"] = True
        self.input_parameters["parallel_total"] = 1
        self.input_parameters["parallel_per_node"] = 4
        self.input_parameters["parallel_per_pool"] = 4

        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
            status="in-use",
            attachments=[
                {
                    "server_id": "d000ef1f-dc19-4982-9383-087498bfde03",
                    "attachment_id": "attachment1",
                }
            ],
        )

        solution = self.strategy.execute()

        # only the volume migration fits in the plan; the attached
        # instance must not use a slot that is already taken
        self.assertEqual(1, len(solution.actions))
        action_types = collections.Counter(
            [action['action_type'] for action in solution.actions]
        )
        self.assertEqual(1, action_types.get("volume_migrate", 0))
        self.assertEqual(0, action_types.get("migrate", 0))

    def test_execute_parallel_total_with_attached_volume_fits_both(self):
        """Volume and attached instance are paired when total allows it.

        With parallel_total=2 there is room for the volume action and
        for the migration of its attached instance, but for nothing
        else. The volume must be planned before the instance it is
        attached to.
        """
        self.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "dst_node": "hostname_1"}
        ]
        self.input_parameters["storage_pools"] = [
            {
                "src_pool": "src1@back1#pool1",
                "dst_pool": "dst1@back1#pool1",
                "src_type": "type1",
                "dst_type": "type1",
            }
        ]
        self.input_parameters["with_attached_volume"] = True
        self.input_parameters["parallel_total"] = 2
        self.input_parameters["parallel_per_node"] = 4
        self.input_parameters["parallel_per_pool"] = 4

        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
            status="in-use",
            attachments=[
                {
                    "server_id": "d000ef1f-dc19-4982-9383-087498bfde03",
                    "attachment_id": "attachment1",
                }
            ],
        )
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            name="volume_2",
        )

        solution = self.strategy.execute()

        # the volume and its attached instance use the two slots
        self.assertEqual(2, len(solution.actions))
        action_types = collections.Counter(
            [action['action_type'] for action in solution.actions]
        )
        self.assertEqual(1, action_types.get("volume_migrate", 0))
        self.assertEqual(1, action_types.get("migrate", 0))
        # the instance is planned right after its attached volume
        self.assertEqual("volume_migrate", solution.actions[0]['action_type'])
        self.assertEqual("migrate", solution.actions[1]['action_type'])
        self.assertEqual(
            "volume_1",
            solution.actions[0]['input_parameters']['resource_name'],
        )
        self.assertEqual(
            "INSTANCE_0",
            solution.actions[1]['input_parameters']['resource_name'],
        )

    def test_execute_mixed_instances_volumes(self):
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            name="volume_2",
        )
        self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
        )
        self.strategy.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "dst_node": "hostname_1"}
        ]
        self.input_parameters["storage_pools"] = [
            {
                "src_pool": "src1@back1#pool1",
                "dst_pool": "dst1@back1#pool1",
                "src_type": "type1",
                "dst_type": "type1",
            }
        ]

        solution = self.strategy.execute()

        # Check volume migrations
        action_types = collections.Counter(
            [action['action_type'] for action in solution.actions]
        )
        expected_vmigrations = [
            {
                'action_type': 'volume_migrate',
                'input_parameters': {
                    'migration_type': 'migrate',
                    'destination_node': 'dst1@back1#pool1',
                    'resource_name': 'volume_1',
                    'resource_id': '74454247-a064-4b34-8f43-89337987720e',
                },
            },
            {
                'action_type': 'volume_migrate',
                'input_parameters': {
                    'migration_type': 'migrate',
                    'destination_node': 'dst1@back1#pool1',
                    'resource_name': 'volume_2',
                    'resource_id': 'a16c811e-2521-4fd3-8779-6a94ccb3be73',
                },
            },
        ]
        expected_vm_migrations = [
            {
                'action_type': 'migrate',
                'input_parameters': {
                    'migration_type': 'live',
                    'source_node': 'hostname_0',
                    'destination_node': 'hostname_1',
                    'resource_name': 'INSTANCE_0',
                    'resource_id': 'd000ef1f-dc19-4982-9383-087498bfde03',
                },
            },
            {
                'action_type': 'migrate',
                'input_parameters': {
                    'migration_type': 'live',
                    'source_node': 'hostname_0',
                    'destination_node': 'hostname_1',
                    'resource_name': 'INSTANCE_1',
                    'resource_id': 'd010ef1f-dc19-4982-9383-087498bfde03',
                },
            },
        ]
        migrated_volumes = [
            action
            for action in solution.actions
            if action['action_type'] == 'volume_migrate'
        ]
        self.assertEqual(2, action_types.get("volume_migrate", 0))
        self.assertEqual(expected_vmigrations, migrated_volumes)

        self.assertEqual(2, action_types.get("migrate", 0))
        migrated_vms = [
            action
            for action in solution.actions
            if action['action_type'] == 'migrate'
        ]
        self.assertEqual(expected_vm_migrations, migrated_vms)

        # All the detached volumes in the pool should be migrated
        volume_indicator = [
            item['value']
            for item in solution.global_efficacy
            if item['name'] == "volume_migrate_ratio"
        ][0]
        self.assertEqual(100, volume_indicator)
        # All the instances in src1 should be migrated
        live_ind = [
            item['value']
            for item in solution.global_efficacy
            if item['name'] == "live_instance_migrate_ratio"
        ][0]
        self.assertEqual(100, live_ind)
        # check that the live migration is the third action, after all
        # volume migrations, since with_attached_volume=False in this test
        second_action = solution.actions[2]['input_parameters']
        self.assertEqual(second_action['migration_type'], 'live')

    def test_execute_mixed_instances_volumes_with_attached(self):
        self.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "dst_node": "hostname_1"}
        ]
        self.input_parameters["storage_pools"] = [
            {
                "src_pool": "src1@back1#pool1",
                "dst_pool": "dst1@back1#pool1",
                "src_type": "type1",
                "dst_type": "type1",
            }
        ]
        self.input_parameters["with_attached_volume"] = True

        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
            status='in-use',
            attachments=[
                {
                    "server_id": "d010ef1f-dc19-4982-9383-087498bfde03",
                    "attachment_id": "attachment1",
                }
            ],
        )
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            name="volume_2",
        )
        self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
        )

        solution = self.strategy.execute()
        # Check migrations
        action_types = collections.Counter(
            [action['action_type'] for action in solution.actions]
        )
        expected_vol_migrations = [
            {
                'action_type': 'volume_migrate',
                'input_parameters': {
                    'migration_type': 'migrate',
                    'destination_node': 'dst1@back1#pool1',
                    'resource_name': 'volume_1',
                    'resource_id': '74454247-a064-4b34-8f43-89337987720e',
                },
            },
            {
                'action_type': 'volume_migrate',
                'input_parameters': {
                    'migration_type': 'migrate',
                    'destination_node': 'dst1@back1#pool1',
                    'resource_name': 'volume_2',
                    'resource_id': 'a16c811e-2521-4fd3-8779-6a94ccb3be73',
                },
            },
        ]
        expected_vm_migrations = [
            {
                'action_type': 'migrate',
                'input_parameters': {
                    'migration_type': 'live',
                    'source_node': 'hostname_0',
                    'destination_node': 'hostname_1',
                    'resource_name': 'INSTANCE_1',
                    'resource_id': 'd010ef1f-dc19-4982-9383-087498bfde03',
                },
            },
            {
                'action_type': 'migrate',
                'input_parameters': {
                    'migration_type': 'live',
                    'source_node': 'hostname_0',
                    'destination_node': 'hostname_1',
                    'resource_name': 'INSTANCE_0',
                    'resource_id': 'd000ef1f-dc19-4982-9383-087498bfde03',
                },
            },
        ]

        migrated_volumes = [
            action
            for action in solution.actions
            if action['action_type'] == 'volume_migrate'
        ]

        self.assertEqual(2, action_types.get("volume_migrate", 0))
        self.assertEqual(expected_vol_migrations, migrated_volumes)
        migrated_vms = [
            action
            for action in solution.actions
            if action['action_type'] == 'migrate'
        ]
        self.assertEqual(2, action_types.get("migrate", 0))
        self.assertEqual(expected_vm_migrations, migrated_vms)

        self.assertEqual(2, action_types.get("migrate", 0))
        # check that the live migration is the second action, before other
        # volume migrations
        second_action = solution.actions[1]['input_parameters']
        self.assertEqual(second_action['migration_type'], 'live')

        # All the detached volumes in the pool should be migrated
        volume_mig_ind = [
            item['value']
            for item in solution.global_efficacy
            if item['name'] == "volume_migrate_ratio"
        ][0]
        self.assertEqual(100, volume_mig_ind)
        # All the attached volumes in the pool should be swapped
        volume_swap_ind = [
            item['value']
            for item in solution.global_efficacy
            if item['name'] == "volume_update_ratio"
        ][0]
        self.assertEqual(100, volume_swap_ind)
        # All the instances in src1 should be migrated
        live_ind = [
            item['value']
            for item in solution.global_efficacy
            if item['name'] == "live_instance_migrate_ratio"
        ][0]
        self.assertEqual(100, live_ind)

    def test_execute_mixed_instances_volumes_with_attached_not_found(self):
        """Test that the strategy handles properly an instance not found.

        If the instance attached to the volume is not in criteria to be
        migrated, the strategy execution should not fail, just skip that
        instance. The instances not attached to be migrated should still
        be migrated, but in the regular order, as if with_attached_volume was
        False.
        """

        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
            status='in-use',
            attachments=[
                {
                    "server_id": "d030ef1f-dc19-4982-9383-087498bfde03",
                    "attachment_id": "attachment1",
                }
            ],
        )
        self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            name="volume_2",
        )
        self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
        )

        self.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "dst_node": "hostname_1"}
        ]
        self.input_parameters["storage_pools"] = [
            {
                "src_pool": "src1@back1#pool1",
                "dst_pool": "dst1@back1#pool1",
                "src_type": "type1",
                "dst_type": "type1",
            }
        ]
        self.input_parameters["with_attached_volume"] = True

        solution = self.strategy.execute()
        # Check migrations
        action_types = collections.Counter(
            [action['action_type'] for action in solution.actions]
        )
        expected_vol_migrations = [
            {
                'action_type': 'volume_migrate',
                'input_parameters': {
                    'migration_type': 'migrate',
                    'destination_node': 'dst1@back1#pool1',
                    'resource_name': 'volume_1',
                    'resource_id': '74454247-a064-4b34-8f43-89337987720e',
                },
            },
            {
                'action_type': 'volume_migrate',
                'input_parameters': {
                    'migration_type': 'migrate',
                    'destination_node': 'dst1@back1#pool1',
                    'resource_name': 'volume_2',
                    'resource_id': 'a16c811e-2521-4fd3-8779-6a94ccb3be73',
                },
            },
        ]
        expected_vm_migrations = [
            {
                'action_type': 'migrate',
                'input_parameters': {
                    'migration_type': 'live',
                    'source_node': 'hostname_0',
                    'destination_node': 'hostname_1',
                    'resource_name': 'INSTANCE_0',
                    'resource_id': 'd000ef1f-dc19-4982-9383-087498bfde03',
                },
            },
            {
                'action_type': 'migrate',
                'input_parameters': {
                    'migration_type': 'live',
                    'source_node': 'hostname_0',
                    'destination_node': 'hostname_1',
                    'resource_name': 'INSTANCE_1',
                    'resource_id': 'd010ef1f-dc19-4982-9383-087498bfde03',
                },
            },
        ]
        migrated_volumes = [
            action
            for action in solution.actions
            if action['action_type'] == 'volume_migrate'
        ]
        self.assertEqual(2, action_types.get("volume_migrate", 0))
        self.assertEqual(expected_vol_migrations, migrated_volumes)
        migrated_vms = [
            action
            for action in solution.actions
            if action['action_type'] == 'migrate'
        ]
        self.assertEqual(2, action_types.get("migrate", 0))
        self.assertEqual(expected_vm_migrations, migrated_vms)

        self.assertEqual(2, action_types.get("migrate", 0))
        # check that the live migration is the third action, after the
        # volume migrations
        second_action = solution.actions[2]['input_parameters']
        self.assertEqual(second_action['migration_type'], 'live')

        # All the detached volumes in the pool should be migrated
        volume_mig_ind = [
            item['value']
            for item in solution.global_efficacy
            if item['name'] == "volume_migrate_ratio"
        ][0]
        self.assertEqual(100, volume_mig_ind)
        # All the attached volumes in the pool should be swapped
        volume_swap_ind = [
            item['value']
            for item in solution.global_efficacy
            if item['name'] == "volume_update_ratio"
        ][0]
        self.assertEqual(100, volume_swap_ind)
        # All the instances in src1 should be migrated
        live_ind = [
            item['value']
            for item in solution.global_efficacy
            if item['name'] == "live_instance_migrate_ratio"
        ][0]
        self.assertEqual(100, live_ind)

    def test_volumes_migration_skips_instance_not_in_model(self):
        """Test that volumes_migration skips instances missing from model.

        If a volume's attachment references an instance UUID that is in the
        migration target list but no longer exists in the compute model,
        the strategy should log a warning and continue rather than fail.
        """
        missing_instance_uuid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        volume_on_src1 = self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
            status='in-use',
            attachments=[
                {
                    "server_id": missing_instance_uuid,
                    "attachment_id": "attachment1",
                }
            ],
        )

        self.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "dst_node": "hostname_1"}
        ]
        self.input_parameters["storage_pools"] = [
            {"src_pool": "src1@back1#pool1", "dst_pool": "dst1@back1#pool1"}
        ]
        self.input_parameters["with_attached_volume"] = True

        fake_target = mock.Mock()
        fake_target.uuid = missing_instance_uuid

        action_counter = strategies.zone_migration.ActionCounter(6, 2, 2)
        self.strategy.volumes_migration(
            [volume_on_src1], action_counter, [fake_target]
        )

        # Volume migration action should still be created
        volume_actions = [
            a
            for a in self.strategy.solution.actions
            if a['action_type'] == 'volume_migrate'
        ]
        self.assertEqual(1, len(volume_actions))
        # No instance migration since the instance was not in the model
        instance_actions = [
            a
            for a in self.strategy.solution.actions
            if a['action_type'] == 'migrate'
        ]
        self.assertEqual(0, len(instance_actions))

    def test_instance_migration_exists(self):
        fake_actions = [
            {'action_type': 'migrate', 'resource_id': 'instance1'},
            {'action_type': 'some_other_action', 'resource_id': 'instance2'},
            {'action_type': 'migrate', 'resource_id': 'instance3'},
        ]

        for action in fake_actions:
            self.strategy.solution.add_action(
                action['action_type'], resource_id=action['resource_id']
            )
        self.assertTrue(self.strategy._instance_migration_exists('instance1'))
        self.assertTrue(self.strategy._instance_migration_exists('instance3'))
        self.assertFalse(self.strategy._instance_migration_exists('instance2'))
        self.assertFalse(self.strategy._instance_migration_exists('instance4'))
        self.assertFalse(self.strategy._instance_migration_exists(None))
        self.assertFalse(self.strategy._instance_migration_exists(''))

    # priority filter #

    def test_get_priority_filter_list(self):
        self.input_parameters["priority"] = {
            "project": ["pj1"],
            "compute_node": ["compute1", "compute2"],
            "compute": ["cpu_num"],
            "storage_pool": ["pool1", "pool2"],
            "storage": ["size"],
        }
        filters = self.strategy.get_priority_filter_list()
        self.assertIn(
            strategies.zone_migration.ComputeHostSortFilter,
            map(lambda l: l.__class__, filters),  # noqa: E741
        )
        self.assertIn(
            strategies.zone_migration.StorageHostSortFilter,
            map(lambda l: l.__class__, filters),  # noqa: E741
        )
        self.assertIn(
            strategies.zone_migration.ProjectSortFilter,
            map(lambda l: l.__class__, filters),  # noqa: E741
        )

    # ComputeHostSortFilter #

    def test_filtered_targets_compute_nodes(self):
        input_parameters = {
            "compute_nodes": [
                {"src_node": "hostname_0", "dst_node": "hostname_1"},
                {"src_node": "hostname_2", "dst_node": "hostname_3"},
            ]
        }
        input_parameters["priority"] = {
            "compute_node": ["hostname_0", "hostname_2"]
        }
        self.strategy.input_parameters = input_parameters

        instance0 = self.strategy.compute_model.get_instance_by_uuid(
            "d000ef1f-dc19-4982-9383-087498bfde03"
        )
        instance1 = self.strategy.compute_model.get_instance_by_uuid(
            "d010ef1f-dc19-4982-9383-087498bfde03"
        )
        instance3 = self.strategy.compute_model.get_instance_by_uuid(
            "d030ef1f-dc19-4982-9383-087498bfde03"
        )
        instance4 = self.strategy.compute_model.get_instance_by_uuid(
            "d040ef1f-dc19-4982-9383-087498bfde03"
        )
        instance5 = self.strategy.compute_model.get_instance_by_uuid(
            "d050ef1f-dc19-4982-9383-087498bfde03"
        )

        targets = self.strategy.filtered_targets()
        self.assertEqual(
            targets.get('instance'),
            [instance0, instance1, instance3, instance4, instance5],
        )

        # Test with different priority
        input_parameters["priority"] = {
            "compute_node": ["hostname_2", "hostname_0"]
        }
        self.strategy.input_parameters = input_parameters
        targets = self.strategy.filtered_targets()
        self.assertEqual(
            targets.get('instance'),
            [instance3, instance4, instance5, instance0, instance1],
        )

    # StorageHostSortFilter #

    def test_filtered_targets_storage_pools(self):
        volume_on_src1 = self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        volume_on_src2 = self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            volume_type="type2",
            name="volume_2",
        )
        self.add_volume_to_model(
            host="src3@back2#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
        )

        self.input_parameters["priority"] = {
            "storage_pool": ["src1@back1#pool1", "src2@back1#pool1"]
        }

        targets = self.strategy.filtered_targets()
        self.assertEqual(
            targets.get("volume"), [volume_on_src1, volume_on_src2]
        )

    # ProjectSortFilter #

    def test_filtered_targets_project(self):
        self.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "dst_node": "hostname_1"},
            {"src_node": "hostname_2", "dst_node": "hostname_3"},
        ]
        self.input_parameters["priority"] = {
            "project": ["91FFFE30-78A0-4152-ACD2-8310FF274DC9"]
        }

        volume_on_src1 = self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
            project_id="26F03131-32CB-4697-9D61-9123F87A8147",
        )
        volume_on_src2 = self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            name="volume_2",
            volume_type="type2",
            project_id="91FFFE30-78A0-4152-ACD2-8310FF274DC9",
        )
        self.add_volume_to_model(
            host="src3@back2#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
            project_id="26F03131-32CB-4697-9D61-9123F87A8148",
        )

        targets = self.strategy.filtered_targets()

        # Instance 0, 3, 4 and 5 are in the project
        # 91FFFE30-78A0-4152-ACD2-8310FF274DC9
        instance0 = self.strategy.compute_model.get_instance_by_uuid(
            "d000ef1f-dc19-4982-9383-087498bfde03"
        )
        instance1 = self.strategy.compute_model.get_instance_by_uuid(
            "d010ef1f-dc19-4982-9383-087498bfde03"
        )
        instance3 = self.strategy.compute_model.get_instance_by_uuid(
            "d030ef1f-dc19-4982-9383-087498bfde03"
        )
        instance4 = self.strategy.compute_model.get_instance_by_uuid(
            "d040ef1f-dc19-4982-9383-087498bfde03"
        )
        instance5 = self.strategy.compute_model.get_instance_by_uuid(
            "d050ef1f-dc19-4982-9383-087498bfde03"
        )

        self.assertEqual(
            targets.get('instance'),
            [instance0, instance3, instance4, instance5, instance1],
        )
        self.assertEqual(
            targets.get('volume'), [volume_on_src2, volume_on_src1]
        )
        self.assertEqual(
            targets,
            {
                "instance": [
                    instance0,
                    instance3,
                    instance4,
                    instance5,
                    instance1,
                ],
                "volume": [volume_on_src2, volume_on_src1],
            },
        )

    # ComputeSpecSortFilter #

    def test_filtered_targets_instance_mem_size(self):
        self.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "dst_node": "hostname_2"},
            {"src_node": "hostname_1", "dst_node": "hostname_3"},
        ]

        self.input_parameters["priority"] = {"compute": ["mem_size"]}

        instance0 = self.strategy.compute_model.get_instance_by_uuid(
            "d000ef1f-dc19-4982-9383-087498bfde03"
        )
        instance1 = self.strategy.compute_model.get_instance_by_uuid(
            "d010ef1f-dc19-4982-9383-087498bfde03"
        )
        instance2 = self.strategy.compute_model.get_instance_by_uuid(
            "d020ef1f-dc19-4982-9383-087498bfde03"
        )

        targets = self.strategy.filtered_targets()

        self.assertEqual(
            targets.get('instance'), [instance1, instance0, instance2]
        )

    def test_filtered_targets_instance_vcpu_num(self):
        self.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "dst_node": "hostname_2"},
            {"src_node": "hostname_1", "dst_node": "hostname_3"},
        ]

        self.input_parameters["priority"] = {"compute": ["vcpu_num"]}

        instance0 = self.strategy.compute_model.get_instance_by_uuid(
            "d000ef1f-dc19-4982-9383-087498bfde03"
        )
        instance1 = self.strategy.compute_model.get_instance_by_uuid(
            "d010ef1f-dc19-4982-9383-087498bfde03"
        )
        instance2 = self.strategy.compute_model.get_instance_by_uuid(
            "d020ef1f-dc19-4982-9383-087498bfde03"
        )

        targets = self.strategy.filtered_targets()
        self.assertEqual(
            targets.get('instance'), [instance2, instance1, instance0]
        )

    def test_filtered_targets_instance_disk_size(self):
        self.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "dst_node": "hostname_2"},
            {"src_node": "hostname_1", "dst_node": "hostname_3"},
        ]
        self.input_parameters["priority"] = {"compute": ["disk_size"]}

        instance0 = self.strategy.compute_model.get_instance_by_uuid(
            "d000ef1f-dc19-4982-9383-087498bfde03"
        )
        instance1 = self.strategy.compute_model.get_instance_by_uuid(
            "d010ef1f-dc19-4982-9383-087498bfde03"
        )
        instance2 = self.strategy.compute_model.get_instance_by_uuid(
            "d020ef1f-dc19-4982-9383-087498bfde03"
        )

        targets = self.strategy.filtered_targets()
        self.assertEqual(
            targets.get('instance'), [instance0, instance2, instance1]
        )

    def test_filtered_targets_instance_created_at(self):
        self.input_parameters["compute_nodes"] = [
            {"src_node": "hostname_0", "dst_node": "hostname_2"},
            {"src_node": "hostname_1", "dst_node": "hostname_3"},
        ]

        self.input_parameters["priority"] = {"compute": ["created_at"]}

        instance0 = self.strategy.compute_model.get_instance_by_uuid(
            "d000ef1f-dc19-4982-9383-087498bfde03"
        )
        instance1 = self.strategy.compute_model.get_instance_by_uuid(
            "d010ef1f-dc19-4982-9383-087498bfde03"
        )
        instance2 = self.strategy.compute_model.get_instance_by_uuid(
            "d020ef1f-dc19-4982-9383-087498bfde03"
        )

        targets = self.strategy.filtered_targets()
        self.assertEqual(
            targets.get('instance'), [instance2, instance1, instance0]
        )

    # StorageSpecSortFilter #

    def test_filtered_targets_storage_size(self):
        volume_on_src1 = self.add_volume_to_model(
            host="src1@back1#pool1",
            size=1,
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
        )
        volume_on_src2 = self.add_volume_to_model(
            host="src2@back1#pool1",
            size=2,
            uuid=volume_uuid_mapping["volume_2"],
            volume_type="type2",
            name="volume_2",
        )
        self.add_volume_to_model(
            host="src3@back2#pool1",
            size=3,
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
        )

        self.input_parameters["priority"] = {"storage": ["size"]}

        targets = self.strategy.filtered_targets()
        self.assertEqual(
            targets.get("volume"), [volume_on_src2, volume_on_src1]
        )

    def test_filtered_targets_storage_created_at(self):
        volume_on_src1 = self.add_volume_to_model(
            host="src1@back1#pool1",
            uuid=volume_uuid_mapping["volume_1"],
            name="volume_1",
            created_at="2017-10-30T00:00:00",
        )
        volume_on_src2 = self.add_volume_to_model(
            host="src2@back1#pool1",
            uuid=volume_uuid_mapping["volume_2"],
            volume_type="type2",
            name="volume_2",
            created_at="1977-03-29T03:03:03",
        )
        self.add_volume_to_model(
            host="src3@back2#pool1",
            uuid=volume_uuid_mapping["volume_3"],
            name="volume_3",
            created_at="1977-03-29T03:03:03",
        )

        self.input_parameters["priority"] = {"storage": ["created_at"]}

        targets = self.strategy.filtered_targets()
        self.assertEqual(
            targets.get("volume"), [volume_on_src2, volume_on_src1]
        )

    def test_get_dst_pool_and_type_matching_src_pool_type(self):
        self.input_parameters["storage_pools"] = [
            {
                "src_pool": "src1@back1#pool1",
                "src_type": "type1",
                "dst_pool": "dst1@back1#pool1",
            },
            {
                "src_pool": "src1@back1#pool1",
                "src_type": "type2",
                "dst_type": "type3",
            },
        ]
        pool = "src1@back1#pool1"
        src_type = "type1"
        dst_pool, dst_type = self.strategy.get_dst_pool_and_type(
            pool, src_type
        )
        self.assertEqual(dst_pool, "dst1@back1#pool1")
        self.assertIsNone(dst_type)

    def test_get_dst_pool_and_type_matching_src_pool(self):
        self.input_parameters["storage_pools"] = [
            {
                "src_pool": "src1@back1#pool1",
                "src_type": "type1",
                "dst_pool": "dst1@back1#pool1",
            },
            {"src_pool": "src1@back1#pool1", "dst_pool": "dst2@back2#pool2"},
        ]
        pool = "src1@back1#pool1"
        src_type = "type1"
        dst_pool, dst_type = self.strategy.get_dst_pool_and_type(
            pool, src_type
        )
        self.assertEqual(dst_pool, "dst1@back1#pool1")
        self.assertIsNone(dst_type)

        # check that after not matching type it falls backs to matching
        # src_pool
        pool = "src1@back1#pool1"
        src_type = "typet"
        dst_pool, dst_type = self.strategy.get_dst_pool_and_type(
            pool, src_type
        )
        self.assertEqual(dst_pool, "dst2@back2#pool2")
        self.assertIsNone(dst_type)

    def test_get_dst_pool_and_type_not_matching_pool(self):
        pool = "src3@back1#pool1"
        src_type = "type5"
        dst_pool, dst_type = self.strategy.get_dst_pool_and_type(
            pool, src_type
        )
        self.assertIsNone(dst_pool)
        self.assertIsNone(dst_type)

    def test_get_dst_pool_and_type_same_src_pool_different_src_type(self):
        self.input_parameters["storage_pools"] = [
            {
                "src_pool": "src1@back1#pool1",
                "src_type": "type1",
                "dst_pool": "dst1@back1#pool1",
            },
            {
                "src_pool": "src1@back1#pool1",
                "src_type": "type2",
                "dst_type": "type3",
            },
        ]
        pool = "src1@back1#pool1"
        src_type = "type2"
        dst_pool, dst_type = self.strategy.get_dst_pool_and_type(
            pool, src_type
        )
        self.assertIsNone(dst_pool)
        self.assertEqual(dst_type, "type3")
        src_type = "type1"
        dst_pool, dst_type = self.strategy.get_dst_pool_and_type(
            pool, src_type
        )
        self.assertEqual(dst_pool, "dst1@back1#pool1")
        self.assertIsNone(dst_type)
