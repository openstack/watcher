# Copyright (c) 2016 Intel Corp
#
# Authors: Junjie-Huang <junjie.huang@intel.com>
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
import collections

from unittest import mock

from watcher.applier.loading import default
from watcher.common import utils
from watcher.decision_engine.strategy import strategies
from watcher.decision_engine.strategy.strategies import workload_balance
from watcher.tests.unit.decision_engine.model import gnocchi_metrics
from watcher.tests.unit.decision_engine.strategy.strategies.test_base import (
    TestBaseStrategy,
)


class TestWorkloadBalance(TestBaseStrategy):
    scenarios = [
        (
            "Gnocchi",
            {
                "datasource": "gnocchi",
                "fake_datasource_cls": gnocchi_metrics.FakeGnocchiMetrics,
            },
        )
    ]

    def setUp(self):
        super().setUp()
        # fake metrics
        self.fake_metrics = self.fake_datasource_cls()

        p_datasource = mock.patch.object(
            strategies.WorkloadBalance,
            "datasource_backend",
            new_callable=mock.PropertyMock,
        )
        self.m_datasource = p_datasource.start()
        self.addCleanup(p_datasource.stop)

        self.m_datasource.return_value = mock.Mock(
            statistic_aggregation=self.fake_metrics.mock_get_statistics_wb
        )
        self.strategy = strategies.WorkloadBalance(
            config=mock.Mock(datasource=self.datasource)
        )
        self.strategy.input_parameters = utils.Struct()
        self.strategy.input_parameters.update(
            {
                'metrics': 'instance_cpu_usage',
                'threshold': 25.0,
                'period': 300,
                'granularity': 300,
            }
        )
        self.strategy.threshold = 25.0
        self.strategy._period = 300
        self.strategy._meter = 'instance_cpu_usage'
        self.strategy._granularity = 300

    def test_group_hosts_by_cpu_util(self):
        model = self.fake_c_cluster.generate_scenario_6_with_2_nodes()
        self.m_c_model.return_value = model
        self.strategy.threshold = 30
        n1, n2, avg, w_map = self.strategy.group_hosts_by_cpu_or_ram_util()
        self.assertEqual(n1[0]['compute_node'].uuid, 'Node_0')
        self.assertEqual(n2[0]['compute_node'].uuid, 'Node_1')
        self.assertEqual(avg, 8.0)

    def test_group_hosts_by_ram_util(self):
        model = self.fake_c_cluster.generate_scenario_6_with_2_nodes()
        self.m_c_model.return_value = model
        self.strategy._meter = 'instance_ram_usage'
        self.strategy.threshold = 30
        n1, n2, avg, w_map = self.strategy.group_hosts_by_cpu_or_ram_util()
        self.assertEqual(n1[0]['compute_node'].uuid, 'Node_0')
        self.assertEqual(n2[0]['compute_node'].uuid, 'Node_1')
        self.assertEqual(avg, 36.5)

    def test_choose_instance_to_migrate(self):
        model = self.fake_c_cluster.generate_scenario_6_with_2_nodes()
        self.m_c_model.return_value = model
        n1, n2, avg, w_map = self.strategy.group_hosts_by_cpu_or_ram_util()
        instance_to_mig = self.strategy.choose_instance_to_migrate(
            n1, avg, w_map
        )
        self.assertEqual(instance_to_mig[0].uuid, 'Node_0')
        self.assertEqual(
            instance_to_mig[1].uuid, "73b09e16-35b7-4922-804e-e8f5d9b740fc"
        )

    def test_choose_instance_notfound(self):
        model = self.fake_c_cluster.generate_scenario_6_with_2_nodes()
        self.m_c_model.return_value = model
        n1, n2, avg, w_map = self.strategy.group_hosts_by_cpu_or_ram_util()
        instances = model.get_all_instances()
        [model.remove_instance(inst) for inst in instances.values()]
        instance_to_mig = self.strategy.choose_instance_to_migrate(
            n1, avg, w_map
        )
        self.assertIsNone(instance_to_mig)

    def test_choose_instance_skips_instance_without_metric(self):
        model = self.fake_c_cluster.generate_scenario_6_with_2_nodes()
        self.m_c_model.return_value = model
        n1, n2, avg, w_map = self.strategy.group_hosts_by_cpu_or_ram_util()
        missing = "73b09e16-35b7-4922-804e-e8f5d9b740fc"
        del w_map[missing]

        self.assertIn("INSTANCE_1", w_map)
        instance_to_mig = self.strategy.choose_instance_to_migrate(
            n1, avg, w_map
        )

        self.assertIsNone(instance_to_mig)

    @mock.patch.object(workload_balance.LOG, 'debug', autospec=True)
    def test_filter_destination_hosts_cpu(self, mock_debug):
        model = self.fake_c_cluster.generate_scenario_6_with_2_nodes()
        self.m_c_model.return_value = model
        self.strategy.datasource = mock.MagicMock(
            statistic_aggregation=self.fake_metrics.mock_get_statistics_wb
        )
        n1, n2, avg, w_map = self.strategy.group_hosts_by_cpu_or_ram_util()
        instance_to_mig = self.strategy.choose_instance_to_migrate(
            n1, avg, w_map
        )
        dest_hosts = self.strategy.filter_destination_hosts(
            n2, instance_to_mig[1], avg, w_map
        )
        self.assertEqual(len(dest_hosts), 1)
        self.assertEqual(dest_hosts[0]['compute_node'].uuid, 'Node_1')
        expected_calls = [
            mock.call(
                'Host usage for %s: %s is %s. Higher than threshold %s: %s',
                'Node_0',
                'host_cpu_usage_percent',
                32.5,
                25.0,
                True,
            ),
            mock.call(
                'Host usage for %s: %s is %s. Higher than threshold %s: %s',
                'Node_1',
                'host_cpu_usage_percent',
                7.5,
                25.0,
                False,
            ),
            mock.call(
                'Host %s evaluated as destination for %s. '
                'Host usage for cpu would be %s.'
                'The threshold is: %s. selected: %s',
                'hostname_1',
                '73b09e16-35b7-4922-804e-e8f5d9b740fc',
                20.0,
                25.0,
                True,
            ),
        ]
        mock_debug.assert_has_calls(expected_calls, any_order=True)

    @mock.patch.object(workload_balance.LOG, 'debug', autospec=True)
    def test_filter_destination_hosts_ram(self, mock_debug):
        model = self.fake_c_cluster.generate_scenario_6_with_2_nodes()
        self.m_c_model.return_value = model
        self.strategy._meter = 'instance_ram_usage'
        self.strategy.threshold = 30.0
        self.strategy.datasource = mock.MagicMock(
            statistic_aggregation=self.fake_metrics.mock_get_statistics_wb
        )
        n1, n2, avg, w_map = self.strategy.group_hosts_by_cpu_or_ram_util()
        instance_to_mig = self.strategy.choose_instance_to_migrate(
            n1, avg, w_map
        )
        dest_hosts = self.strategy.filter_destination_hosts(
            n2, instance_to_mig[1], avg, w_map
        )
        self.assertEqual(len(dest_hosts), 1)
        self.assertEqual(dest_hosts[0]['compute_node'].uuid, 'Node_1')
        expected_calls = [
            mock.call(
                'Host usage for %s: %s is %s. Higher than threshold %s: %s',
                'Node_0',
                'host_ram_usage_percent',
                37.121212121212125,
                30.0,
                True,
            ),
            mock.call(
                'Host usage for %s: %s is %s. Higher than threshold %s: %s',
                'Node_1',
                'host_ram_usage_percent',
                18.181818181818183,
                30.0,
                False,
            ),
            mock.call(
                'Host %s evaluated as destination for %s. '
                'Host usage for ram would be %s.'
                'The threshold is: %s. selected: %s',
                'hostname_1',
                '73b09e16-35b7-4922-804e-e8f5d9b740fc',
                25.0,
                30.0,
                True,
            ),
        ]
        mock_debug.assert_has_calls(expected_calls, any_order=True)

    def test_execute_no_workload(self):
        model = (
            self.fake_c_cluster.generate_scenario_4_with_1_node_no_instance()
        )
        self.m_c_model.return_value = model
        solution = self.strategy.execute()
        self.assertEqual([], solution.actions)

    def test_execute(self):
        model = self.fake_c_cluster.generate_scenario_6_with_2_nodes()
        self.m_c_model.return_value = model
        solution = self.strategy.execute()
        actions_counter = collections.Counter(
            [action.get('action_type') for action in solution.actions]
        )

        num_migrations = actions_counter.get("migrate", 0)
        self.assertEqual(num_migrations, 1)

    def test_check_parameters(self):
        model = self.fake_c_cluster.generate_scenario_6_with_2_nodes()
        self.m_c_model.return_value = model
        solution = self.strategy.execute()
        loader = default.DefaultActionLoader()
        for action in solution.actions:
            loaded_action = loader.load(action['action_type'])
            loaded_action.input_parameters = action['input_parameters']
            loaded_action.validate_parameters()

    def test_get_datasource_metrics_with_meter(self):
        self.strategy._meter = 'instance_ram_usage'
        self.assertEqual(
            ['instance_ram_usage'], self.strategy.get_datasource_metrics()
        )

    def test_get_datasource_metrics_without_meter(self):
        self.strategy._meter = None
        result = self.strategy.get_datasource_metrics()
        self.assertEqual(
            workload_balance.WorkloadBalance.DATASOURCE_METRICS, result
        )

    def test_get_period(self):
        self.strategy.input_parameters = utils.Struct()
        self.strategy.input_parameters.update({'period': 200})
        self.assertEqual(200, self.strategy.get_period('instance'))

    def test_get_period_default(self):
        self.assertEqual(300, self.strategy.get_period('instance'))

    def test_get_granularity(self):
        self.strategy.input_parameters = utils.Struct()
        self.strategy.input_parameters.update({'granularity': 500})
        self.assertEqual(500, self.strategy.get_granularity('instance'))

    def test_get_aggregate(self):
        self.assertEqual('mean', self.strategy.get_aggregate('instance'))
