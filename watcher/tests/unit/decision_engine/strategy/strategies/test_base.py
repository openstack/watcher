# Copyright (c) 2019 European Organization for Nuclear Research (CERN)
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

from unittest import mock

from watcher.common import exception
from watcher.decision_engine.datasources import manager
from watcher.decision_engine.model import model_root
from watcher.decision_engine.model.collector import base as collector_base
from watcher.decision_engine.strategy import strategies
from watcher.tests.unit import base
from watcher.tests.unit.decision_engine.model import faker_cluster_state


class TestBaseStrategy(base.TestCase):
    def setUp(self):
        super().setUp()

        # fake cluster
        self.fake_c_cluster = faker_cluster_state.FakerModelCollector()

        p_c_model = mock.patch.object(
            strategies.BaseStrategy,
            "compute_model",
            new_callable=mock.PropertyMock,
        )
        self.p_c_model = p_c_model
        self.m_c_model = p_c_model.start()
        self.addCleanup(p_c_model.stop)

        p_audit_scope = mock.patch.object(
            strategies.BaseStrategy,
            "audit_scope",
            new_callable=mock.PropertyMock,
        )
        self.m_audit_scope = p_audit_scope.start()
        self.addCleanup(p_audit_scope.stop)

        self.m_audit_scope.return_value = mock.Mock()

        self.m_c_model.return_value = model_root.ModelRoot()
        self.strategy = strategies.DummyStrategy(config=mock.Mock())


class TestBaseStrategyDatasource(TestBaseStrategy):
    def setUp(self):
        super().setUp()
        self.strategy = strategies.DummyStrategy(
            config=mock.Mock(datasources=None)
        )

    @mock.patch.object(strategies.BaseStrategy, 'osc', None)
    @mock.patch.object(manager, 'DataSourceManager')
    @mock.patch.object(strategies.base, 'CONF')
    def test_global_preference(self, m_conf, m_manager):
        """Test if the global preference is used"""
        dss = ['gnocchi']
        m_conf.watcher_datasources.datasources = dss

        # Make sure we access the property and not the underlying function.
        m_manager.return_value.get_backend.return_value = (
            mock.NonCallableMock()
        )

        # Access the property so that the configuration is read in order to
        # get the correct datasource
        self.strategy.datasource_backend

        m_manager.assert_called_once_with(
            config=m_conf.watcher_datasources, osc=None
        )

    @mock.patch.object(strategies.BaseStrategy, 'osc', None)
    @mock.patch.object(manager, 'DataSourceManager')
    @mock.patch.object(strategies.base, 'CONF')
    def test_global_preference_reverse(self, m_conf, m_manager):
        """Test if the global preference is used with another order"""
        dss = ['gnocchi']
        m_conf.watcher_datasources.datasources = dss

        # Make sure we access the property and not the underlying function.
        m_manager.return_value.get_backend.return_value = (
            mock.NonCallableMock()
        )

        # Access the property so that the configuration is read in order to
        # get the correct datasource
        self.strategy.datasource_backend

        m_manager.assert_called_once_with(
            config=m_conf.watcher_datasources, osc=None
        )

    @mock.patch.object(strategies.BaseStrategy, 'osc', None)
    @mock.patch.object(manager, 'DataSourceManager')
    @mock.patch.object(strategies.base, 'CONF')
    def test_strategy_preference_override(self, m_conf, m_manager):
        """Test if the global preference can be overridden"""

        datasources = mock.Mock(datasources=['gnocchi'])

        self.strategy = strategies.DummyStrategy(config=datasources)

        m_conf.watcher_datasources.datasources = ['gnocchi']

        # Access the property so that the configuration is read in order to
        # get the correct datasource
        self.strategy.datasource_backend

        m_manager.assert_called_once_with(config=datasources, osc=None)


class TestBaseStrategyException(TestBaseStrategy):
    def setUp(self):
        super().setUp()

    def test_exception_model(self):
        self.m_c_model.return_value = None
        self.assertRaises(
            exception.ClusterStateNotDefined, self.strategy.execute
        )

    @mock.patch.object(
        collector_base.BaseClusterDataModelCollector,
        'get_latest_cluster_data_model',
    )
    def test_exception_stale_cdm(self, mock_get_model):
        # A stale model must be reported as ClusterStateStale, not
        # ClusterStateNotDefined. This exercises the real compute_model
        # property, so the compute_model PropertyMock is stopped for this
        # test.
        self.p_c_model.stop()
        self.addCleanup(self.p_c_model.start)

        self.strategy = strategies.DummyStrategy(config=mock.Mock())
        mock_get_model.return_value = model_root.ModelRoot(stale=True)

        self.assertRaises(exception.ClusterStateStale, self.strategy.execute)


class TestBaseStrategyGetters(TestBaseStrategy):
    """Tests for BaseStrategy getter methods (default stubs)."""

    def test_get_datasource_metrics_default(self):
        self.assertEqual([], self.strategy.get_datasource_metrics())

    def test_get_period_default(self):
        self.assertIsNone(self.strategy.get_period('compute_node'))

    def test_get_granularity_default(self):
        self.assertIsNone(self.strategy.get_granularity('compute_node'))

    def test_get_aggregate_default(self):
        self.assertIsNone(self.strategy.get_aggregate('compute_node'))
