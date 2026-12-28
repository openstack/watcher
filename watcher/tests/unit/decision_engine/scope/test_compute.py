# Copyright (c) 2016 Servionica
#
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

from unittest import mock

import fixtures

from jsonschema import validators

from watcher.api.controllers.v1 import audit_template
from watcher.common import exception
from watcher.common import nova_helper
from watcher.decision_engine.model import model_root
from watcher.decision_engine.scope import compute
from watcher.tests.unit import base
from watcher.tests.unit.decision_engine.model import faker_cluster_state
from watcher.tests.unit.decision_engine.scope import fake_scopes


class TestComputeScope(base.TestCase):
    def setUp(self):
        super().setUp()
        self.useFixture(
            fixtures.MockPatch("watcher.common.clients.get_sdk_connection")
        )
        self.fake_cluster = faker_cluster_state.FakerModelCollector()

    @mock.patch.object(nova_helper.NovaHelper, 'get_service_list')
    def test_get_scoped_model_with_zones_and_instances(self, mock_zone_list):
        cluster = self.fake_cluster.generate_scenario_1()
        audit_scope = fake_scopes.fake_scope_1
        mock_zone_list.return_value = [
            mock.Mock(zone=f'AZ{i}', host=f'hostname_{i}') for i in range(4)
        ]
        model = compute.ComputeScope(
            audit_scope, mock.Mock()
        ).get_scoped_model(cluster)

        # NOTE(adisky):INSTANCE_6 is not excluded from model it will be tagged
        # as 'exclude' TRUE, blueprint compute-cdm-include-all-instances
        expected_edges = [
            ('d020ef1f-dc19-4982-9383-087498bfde03', 'Node_1'),
            ('d060ef1f-dc19-4982-9383-087498bfde03', 'Node_3'),
        ]
        self.assertEqual(sorted(expected_edges), sorted(model.edges()))

    @mock.patch.object(nova_helper.NovaHelper, 'get_service_list')
    def test_get_scoped_model_without_scope(self, mock_zone_list):
        model = self.fake_cluster.generate_scenario_1()
        compute.ComputeScope([], mock.Mock()).get_scoped_model(model)
        assert not mock_zone_list.called

    @mock.patch.object(nova_helper.NovaHelper, 'get_service_list')
    def test_get_scoped_model_stale_is_returned_unchanged(self, mock_svc):
        # A stale model is empty and cannot be scoped; it must be returned
        # unchanged so strategies can raise ClusterStateStale instead of
        # ClusterStateNotDefined (bug 2193987).
        model = model_root.ModelRoot(stale=True)
        scope = [{'compute': [{'host_aggregates': [{'name': 'agg'}]}]}]

        result = compute.ComputeScope(scope, mock.Mock()).get_scoped_model(
            model
        )

        self.assertIs(model, result)
        self.assertTrue(result.stale)
        assert not mock_svc.called

    def test_storage_only_scope_does_not_filter_compute_model(self):
        model = self.fake_cluster.generate_scenario_1()
        nodes = set(model.get_all_compute_nodes())
        scope = [{'storage': [{'volume_types': [{'name': 'ssd'}]}]}]

        result = compute.ComputeScope(scope, mock.Mock()).get_scoped_model(
            model
        )

        self.assertIs(model, result)
        self.assertEqual(nodes, set(result.get_all_compute_nodes()))

    def test_remove_instance(self):
        model = self.fake_cluster.generate_scenario_1()
        compute.ComputeScope([], mock.Mock()).remove_instance(
            model,
            model.get_instance_by_uuid('d020ef1f-dc19-4982-9383-087498bfde03'),
            'Node_1',
        )
        expected_edges = [
            ('d000ef1f-dc19-4982-9383-087498bfde03', 'Node_0'),
            ('d010ef1f-dc19-4982-9383-087498bfde03', 'Node_0'),
            ('d030ef1f-dc19-4982-9383-087498bfde03', 'Node_2'),
            ('d040ef1f-dc19-4982-9383-087498bfde03', 'Node_2'),
            ('d050ef1f-dc19-4982-9383-087498bfde03', 'Node_2'),
            ('d060ef1f-dc19-4982-9383-087498bfde03', 'Node_3'),
            ('d070ef1f-dc19-4982-9383-087498bfde03', 'Node_4'),
        ]
        self.assertEqual(sorted(expected_edges), sorted(model.edges()))

    @mock.patch.object(nova_helper.NovaHelper, 'get_aggregate_list')
    def test_collect_aggregates(self, mock_aggregate):
        allowed_nodes = []
        mock_aggregate.return_value = [
            mock.Mock(id=i, hosts=[f'Node_{i}']) for i in range(2)
        ]
        compute.ComputeScope(
            [{'host_aggregates': [{'id': 1}, {'id': 2}]}], mock.Mock()
        )._collect_aggregates([{'id': 1}, {'id': 2}], allowed_nodes)
        self.assertEqual(['Node_1'], allowed_nodes)

    @mock.patch.object(nova_helper.NovaHelper, 'get_aggregate_list')
    def test_aggregates_wildcard_is_used(self, mock_aggregate):
        allowed_nodes = []
        mock_aggregate.return_value = [
            mock.Mock(id=i, hosts=[f'Node_{i}']) for i in range(2)
        ]
        compute.ComputeScope(
            [{'host_aggregates': [{'id': '*'}]}], mock.Mock()
        )._collect_aggregates([{'id': '*'}], allowed_nodes)
        self.assertEqual(['Node_0', 'Node_1'], allowed_nodes)

    @mock.patch.object(nova_helper.NovaHelper, 'get_aggregate_list')
    def test_aggregates_wildcard_with_other_ids(self, mock_aggregate):
        allowed_nodes = []
        mock_aggregate.return_value = [mock.Mock(id=i) for i in range(2)]
        scope_handler = compute.ComputeScope(
            [{'host_aggregates': [{'id': '*'}, {'id': 1}]}], mock.Mock()
        )
        self.assertRaises(
            exception.WildcardCharacterIsUsed,
            scope_handler._collect_aggregates,
            [{'id': '*'}, {'id': 1}],
            allowed_nodes,
        )

    @mock.patch.object(nova_helper.NovaHelper, 'get_aggregate_list')
    def test_aggregates_with_names_and_ids(self, mock_aggregate):
        allowed_nodes = []
        mock_collection = [
            mock.Mock(id=i, hosts=[f'Node_{i}']) for i in range(2)
        ]
        mock_collection[0].name = 'HA_0'
        mock_collection[1].name = 'HA_1'

        mock_aggregate.return_value = mock_collection

        compute.ComputeScope(
            [{'host_aggregates': [{'name': 'HA_1'}, {'id': 0}]}], mock.Mock()
        )._collect_aggregates([{'name': 'HA_1'}, {'id': 0}], allowed_nodes)
        self.assertEqual(['Node_0', 'Node_1'], allowed_nodes)

    @mock.patch.object(nova_helper.NovaHelper, 'get_service_list')
    def test_collect_zones(self, mock_zone_list):
        allowed_nodes = []
        mock_zone_list.return_value = [
            mock.Mock(zone="AZ1", host="Node_0"),
            mock.Mock(zone="AZ1", host="Node_1"),
            mock.Mock(zone="AZ2", host="Node_2"),
            mock.Mock(zone="AZ2", host="Node_3"),
        ]
        compute.ComputeScope(
            [{'availability_zones': [{'name': "AZ1"}]}], mock.Mock()
        )._collect_zones([{'name': "AZ1"}], allowed_nodes)
        self.assertEqual(['Node_0', 'Node_1'], sorted(allowed_nodes))

    @mock.patch.object(nova_helper.NovaHelper, 'get_service_list')
    def test_zones_wildcard_is_used(self, mock_zone_list):
        allowed_nodes = []
        mock_zone_list.return_value = [
            mock.Mock(zone="AZ1", host="Node_0"),
            mock.Mock(zone="AZ1", host="Node_1"),
            mock.Mock(zone="AZ2", host="Node_2"),
            mock.Mock(zone="AZ2", host="Node_3"),
        ]
        compute.ComputeScope(
            [{'availability_zones': [{'name': "*"}]}], mock.Mock()
        )._collect_zones([{'name': "*"}], allowed_nodes)
        self.assertEqual(
            ['Node_0', 'Node_1', 'Node_2', 'Node_3'], sorted(allowed_nodes)
        )

    @mock.patch.object(nova_helper.NovaHelper, 'get_service_list')
    def test_zones_wildcard_with_other_ids(self, mock_zone_list):
        allowed_nodes = []
        mock_zone_list.return_value = [
            mock.Mock(zone="AZ1", host="Node_0"),
            mock.Mock(zone="AZ1", host="Node_1"),
            mock.Mock(zone="AZ2", host="Node_2"),
            mock.Mock(zone="AZ2", host="Node_3"),
        ]
        scope_handler = compute.ComputeScope(
            [{'availability_zones': [{'name': "*"}, {'name': 'AZ1'}]}],
            mock.Mock(),
        )
        self.assertRaises(
            exception.WildcardCharacterIsUsed,
            scope_handler._collect_zones,
            [{'name': "*"}, {'name': 'AZ1'}],
            allowed_nodes,
        )

    def test_compute_schema(self):
        test_scope = fake_scopes.compute_scope
        validators.Draft4Validator(
            audit_template.AuditTemplatePostType._build_schema()
        ).validate(test_scope)

    @mock.patch.object(nova_helper.NovaHelper, 'get_aggregate_list')
    def test_exclude_resource(self, mock_aggregate):
        mock_collection = [
            mock.Mock(id=i, hosts=[f'Node_{i}']) for i in range(2)
        ]
        mock_collection[0].name = 'HA_0'
        mock_collection[1].name = 'HA_1'
        mock_aggregate.return_value = mock_collection

        resources_to_exclude = [
            {'host_aggregates': [{'name': 'HA_1'}, {'id': 0}]},
            {'instances': [{'uuid': 'INSTANCE_1'}, {'uuid': 'INSTANCE_2'}]},
            {'compute_nodes': [{'name': 'Node_2'}, {'name': 'Node_3'}]},
            {'instance_metadata': [{'optimize': True}, {'optimize1': False}]},
            {'projects': [{'uuid': 'PROJECT_1'}, {'uuid': 'PROJECT_2'}]},
        ]
        instances_to_exclude = []
        nodes_to_exclude = []
        instance_metadata = []
        projects_to_exclude = []
        compute.ComputeScope([], mock.Mock()).exclude_resources(
            resources_to_exclude,
            instances=instances_to_exclude,
            nodes=nodes_to_exclude,
            instance_metadata=instance_metadata,
            projects=projects_to_exclude,
        )

        self.assertEqual(
            ['Node_0', 'Node_1', 'Node_2', 'Node_3'], sorted(nodes_to_exclude)
        )
        self.assertEqual(
            ['INSTANCE_1', 'INSTANCE_2'], sorted(instances_to_exclude)
        )
        self.assertEqual(
            [{'optimize': True}, {'optimize1': False}], instance_metadata
        )
        self.assertEqual(
            ['PROJECT_1', 'PROJECT_2'], sorted(projects_to_exclude)
        )

    def test_exclude_instances_with_given_metadata(self):
        cluster = self.fake_cluster.generate_scenario_1()
        instance_metadata = [{'optimize': True}]
        instances_to_remove = set()
        compute.ComputeScope(
            [], mock.Mock()
        ).exclude_instances_with_given_metadata(
            instance_metadata, cluster, instances_to_remove
        )
        instance_uuids = sorted(
            [f'd{i:02}0ef1f-dc19-4982-9383-087498bfde03' for i in range(35)]
        )
        self.assertEqual(instance_uuids, sorted(instances_to_remove))

        instance_metadata = [{'optimize': False}]
        instances_to_remove = set()
        compute.ComputeScope(
            [], mock.Mock()
        ).exclude_instances_with_given_metadata(
            instance_metadata, cluster, instances_to_remove
        )
        self.assertEqual(set(), instances_to_remove)

    def test_exclude_instances_with_given_project(self):
        cluster = self.fake_cluster.generate_scenario_1()
        instances_to_exclude = set()
        projects_to_exclude = [
            '26F03131-32CB-4697-9D61-9123F87A8147',
            '109F7909-0607-4712-B32C-5CC6D49D2F15',
        ]
        compute.ComputeScope(
            [], mock.Mock()
        ).exclude_instances_with_given_project(
            projects_to_exclude, cluster, instances_to_exclude
        )
        self.assertEqual(
            [
                'd010ef1f-dc19-4982-9383-087498bfde03',
                'd020ef1f-dc19-4982-9383-087498bfde03',
            ],
            sorted(instances_to_exclude),
        )

    def test_remove_nodes_from_model(self):
        model = self.fake_cluster.generate_scenario_1()
        compute.ComputeScope([], mock.Mock()).remove_nodes_from_model(
            ['hostname_1', 'hostname_2'], model
        )
        expected_edges = [
            ('d000ef1f-dc19-4982-9383-087498bfde03', 'Node_0'),
            ('d010ef1f-dc19-4982-9383-087498bfde03', 'Node_0'),
            ('d060ef1f-dc19-4982-9383-087498bfde03', 'Node_3'),
            ('d070ef1f-dc19-4982-9383-087498bfde03', 'Node_4'),
        ]
        self.assertEqual(sorted(expected_edges), sorted(model.edges()))

    def test_update_exclude_instances_in_model(self):
        model = self.fake_cluster.generate_scenario_1()
        compute.ComputeScope([], mock.Mock()).update_exclude_instance_in_model(
            [
                'd010ef1f-dc19-4982-9383-087498bfde03',
                'd020ef1f-dc19-4982-9383-087498bfde03',
            ],
            model,
        )
        expected_edges = [
            ('d000ef1f-dc19-4982-9383-087498bfde03', 'Node_0'),
            ('d010ef1f-dc19-4982-9383-087498bfde03', 'Node_0'),
            ('d020ef1f-dc19-4982-9383-087498bfde03', 'Node_1'),
            ('d030ef1f-dc19-4982-9383-087498bfde03', 'Node_2'),
            ('d040ef1f-dc19-4982-9383-087498bfde03', 'Node_2'),
            ('d050ef1f-dc19-4982-9383-087498bfde03', 'Node_2'),
            ('d060ef1f-dc19-4982-9383-087498bfde03', 'Node_3'),
            ('d070ef1f-dc19-4982-9383-087498bfde03', 'Node_4'),
        ]
        self.assertEqual(sorted(expected_edges), sorted(model.edges()))
        self.assertFalse(
            model.get_instance_by_uuid(
                'd000ef1f-dc19-4982-9383-087498bfde03'
            ).watcher_exclude
        )
        self.assertTrue(
            model.get_instance_by_uuid(
                'd010ef1f-dc19-4982-9383-087498bfde03'
            ).watcher_exclude
        )

    @mock.patch.object(nova_helper.NovaHelper, 'get_aggregate_list')
    def test_get_scoped_model_with_hostaggregate_null(self, mock_list):
        cluster = self.fake_cluster.generate_scenario_1()
        audit_scope = fake_scopes.fake_scope_3
        mock_list.return_value = [
            mock.Mock(id=i, name=f"HA_{i}") for i in range(2)
        ]
        model = compute.ComputeScope(
            audit_scope, mock.Mock()
        ).get_scoped_model(cluster)
        self.assertEqual(0, len(model.edges()))

    @mock.patch.object(nova_helper.NovaHelper, 'get_service_list')
    def test_get_scoped_model_applies_every_key_in_one_entry(
        self, mock_zone_list
    ):
        """Keys in one scope entry give the same model as separate entries"""
        mock_zone_list.return_value = [
            mock.Mock(zone=f'AZ{i}', host=f'hostname_{i}') for i in range(5)
        ]
        cluster = self.fake_cluster.generate_scenario_1()
        # An instance that is not hosted on the excluded node.
        instance_uuid = next(
            i.uuid
            for i in cluster.get_all_instances().values()
            if cluster.get_node_by_instance_uuid(i.uuid).hostname
            != 'hostname_0'
        )
        zones = {'availability_zones': [{'name': '*'}]}
        exclude = {
            'exclude': [
                {'compute_nodes': [{'name': 'hostname_0'}]},
                {'instances': [{'uuid': instance_uuid}]},
            ]
        }
        models = []
        for rules in ([zones, exclude], [dict(zones, **exclude)]):
            models.append(
                compute.ComputeScope(
                    [{'compute': rules}], mock.Mock()
                ).get_scoped_model(self.fake_cluster.generate_scenario_1())
            )
        separate, one_entry = models

        def nodes(model):
            return sorted(
                n.hostname for n in model.get_all_compute_nodes().values()
            )

        def excluded(model):
            return sorted(
                i.uuid
                for i in model.get_all_instances().values()
                if i.watcher_exclude
            )

        self.assertNotIn('hostname_0', nodes(separate))
        self.assertEqual([instance_uuid], excluded(separate))
        self.assertEqual(nodes(separate), nodes(one_entry))
        self.assertEqual(excluded(separate), excluded(one_entry))

    @mock.patch.object(nova_helper.NovaHelper, 'get_service_list')
    def test_get_scoped_model_with_multi_scopes(self, mock_zone_list):
        cluster = self.fake_cluster.generate_scenario_1()
        # includes compute and storage scope
        audit_scope = []
        audit_scope.extend(fake_scopes.fake_scope_1)
        audit_scope.extend(fake_scopes.fake_scope_2)
        mock_zone_list.return_value = [
            mock.Mock(zone=f'AZ{i}', host=f'hostname_{i}') for i in range(4)
        ]
        model = compute.ComputeScope(
            audit_scope, mock.Mock()
        ).get_scoped_model(cluster)

        # NOTE(adisky):INSTANCE_6 is not excluded from model it will be tagged
        # as 'exclude' TRUE, blueprint compute-cdm-include-all-instances
        expected_edges = [
            ('d020ef1f-dc19-4982-9383-087498bfde03', 'Node_1'),
            ('d060ef1f-dc19-4982-9383-087498bfde03', 'Node_3'),
        ]
        self.assertEqual(sorted(expected_edges), sorted(model.edges()))
