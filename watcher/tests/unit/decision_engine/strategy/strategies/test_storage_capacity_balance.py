# Copyright (c) 2017 ZTE
#
# Authors: Canwei Li <li.canwei2@zte.com.cn>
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

from watcher.common import cinder_helper
from watcher.common import clients
from watcher.common import utils
from watcher.decision_engine.strategy import strategies
from watcher.tests.unit.common import utils as test_utils
from watcher.tests.unit.decision_engine.model import faker_cluster_state
from watcher.tests.unit.decision_engine.strategy.strategies.test_base import (
    TestBaseStrategy,
)


class TestStorageCapacityBalance(
    test_utils.CinderResourcesMixin, TestBaseStrategy
):
    def create_openstacksdk_pool(self, **kwargs):
        return cinder_helper.StoragePool.from_openstacksdk(
            super().create_openstacksdk_pool(**kwargs)
        )

    def create_openstacksdk_volume(self, **kwargs):
        return cinder_helper.Volume.from_openstacksdk(
            super().create_openstacksdk_volume(**kwargs)
        )

    def create_openstacksdk_volume_snapshot(self, **kwargs):
        return cinder_helper.VolumeSnapshot.from_openstacksdk(
            super().create_openstacksdk_volume_snapshot(**kwargs)
        )

    def create_openstacksdk_volume_type(self, **kwargs):
        return cinder_helper.VolumeType.from_openstacksdk(
            super().create_openstacksdk_volume_type(**kwargs)
        )

    def setUp(self):
        super().setUp()

        self.fake_pool1 = self.create_openstacksdk_pool(
            name='host1@IPSAN-1#pool1',
            free_capacity_gb='60',
            total_capacity_gb='100',
            allocated_capacity_gb='90',
            volume_backend_name='pool1',
        )
        self.fake_pool2 = self.create_openstacksdk_pool(
            name='host1@IPSAN-1#pool2',
            free_capacity_gb='20',
            total_capacity_gb='100',
            allocated_capacity_gb='80',
            volume_backend_name='pool2',
        )
        self.fake_pool3 = self.create_openstacksdk_pool(
            name='host1@IPSAN-1#local_vstorage',
            free_capacity_gb='20',
            total_capacity_gb='100',
            allocated_capacity_gb='80',
            volume_backend_name='local_vstorage',
        )
        self.fake_pools = [self.fake_pool1, self.fake_pool2, self.fake_pool3]

        self.fake_vol1 = self.create_openstacksdk_volume(
            id='922d4762-0bc5-4b30-9cb9-48ab644dd861',
            name='test_volume1',
            size=4,
            status='available',
            bootable='true',
            migration_status='success',
            volume_type='type2',
            host='host1@IPSAN-1#pool2',
        )
        self.fake_vol2 = self.create_openstacksdk_volume(
            id='922d4762-0bc5-4b30-9cb9-48ab644dd862',
            name='test_volume2',
            size=10,
            status='in-use',
            volume_type=None,
            host='host1@IPSAN-1#pool2',
        )
        self.fake_vol3 = self.create_openstacksdk_volume(
            id='922d4762-0bc5-4b30-9cb9-48ab644dd863',
            name='test_volume3',
            size=4,
            status='in-use',
            bootable='true',
            volume_type='type2',
            host='host1@IPSAN-1#pool2',
        )
        self.fake_vol4 = self.create_openstacksdk_volume(
            id='922d4762-0bc5-4b30-9cb9-48ab644dd864',
            name='test_volume4',
            size=10,
            status='error',
            bootable='true',
            volume_type=None,
            host='host1@IPSAN-1#pool2',
        )
        self.fake_vol5 = self.create_openstacksdk_volume(
            id='922d4762-0bc5-4b30-9cb9-48ab644dd865',
            name='test_volume5',
            size=15,
            status='in-use',
            bootable='true',
            volume_type=None,
            host='host1@IPSAN-1#pool2',
        )

        self.fake_volumes = [
            self.fake_vol1,
            self.fake_vol2,
            self.fake_vol3,
            self.fake_vol4,
            self.fake_vol5,
        ]

        self.fake_snap = [
            self.create_openstacksdk_volume_snapshot(
                volume_id='922d4762-0bc5-4b30-9cb9-48ab644dd865'
            )
        ]

        self.fake_types = [
            self.create_openstacksdk_volume_type(
                name='type1', extra_specs={'volume_backend_name': 'pool1'}
            ),
            self.create_openstacksdk_volume_type(
                name='type2', extra_specs={'volume_backend_name': 'pool2'}
            ),
        ]

        self.fake_c_cluster = faker_cluster_state.FakerStorageModelCollector()

        osc = clients.OpenStackClients()

        self.useFixture(
            fixtures.MockPatch("watcher.common.clients.get_sdk_connection")
        )
        self.m_cinder = cinder_helper.CinderHelper()

        self.m_cinder.get_storage_pool_list = mock.Mock(
            return_value=self.fake_pools
        )
        self.m_cinder.get_volume_list = mock.Mock(
            return_value=self.fake_volumes
        )
        self.m_cinder.get_volume_snapshots_list = mock.Mock(
            return_value=self.fake_snap
        )
        self.m_cinder.get_volume_type_list = mock.Mock(
            return_value=self.fake_types
        )

        model = self.fake_c_cluster.generate_scenario_1()
        self.m_c_model.return_value = model

        self.strategy = strategies.StorageCapacityBalance(
            config=mock.Mock(), osc=osc
        )
        self.strategy._cinder = self.m_cinder
        self.strategy.input_parameters = utils.Struct()
        self.strategy.input_parameters.update({'volume_threshold': 80.0})
        self.strategy.volume_threshold = 80.0

    def test_get_pools(self):
        self.strategy.config.ex_pools = "local_vstorage"
        pools = self.strategy.get_pools(self.m_cinder)
        self.assertEqual(len(pools), 2)

    def test_get_volumes(self):
        volumes = self.strategy.get_volumes(self.m_cinder)
        self.assertEqual(len(volumes), 3)

    def test_group_pools(self):
        self.strategy.config.ex_pools = "local_vstorage"
        pools = self.strategy.get_pools(self.m_cinder)
        over_pools, under_pools = self.strategy.group_pools(pools, 0.50)
        self.assertEqual(len(under_pools), 1)
        self.assertEqual(len(over_pools), 1)

        over_pools, under_pools = self.strategy.group_pools(pools, 0.85)
        self.assertEqual(len(under_pools), 2)
        self.assertEqual(len(over_pools), 0)

        over_pools, under_pools = self.strategy.group_pools(pools, 0.30)
        self.assertEqual(len(under_pools), 0)
        self.assertEqual(len(over_pools), 2)

    def test_get_volume_type_by_name(self):
        vol_type = self.strategy.get_volume_type_by_name(
            self.m_cinder, 'pool1'
        )
        self.assertEqual(len(vol_type), 1)

        vol_type = self.strategy.get_volume_type_by_name(
            self.m_cinder, 'ks3200'
        )
        self.assertEqual(len(vol_type), 0)

    def test_check_pool_type(self):
        pool_type = self.strategy.check_pool_type(
            self.fake_vol3, self.fake_pool1
        )
        self.assertIsNotNone(pool_type)

        pool_type = self.strategy.check_pool_type(
            self.fake_vol3, self.fake_pool2
        )
        self.assertIsNone(pool_type)

    def test_migrate_fit(self):
        self.strategy.config.ex_pools = "local_vstorage"
        pools = self.strategy.get_pools(self.m_cinder)
        self.strategy.source_pools, self.strategy.dest_pools = (
            self.strategy.group_pools(pools, 0.60)
        )
        target_pool = self.strategy.migrate_fit(self.fake_vol2, 0.60)
        self.assertIsNotNone(target_pool)

        target_pool = self.strategy.migrate_fit(self.fake_vol3, 0.50)
        self.assertIsNone(target_pool)

        target_pool = self.strategy.migrate_fit(self.fake_vol5, 0.60)
        self.assertIsNone(target_pool)

    def test_retype_fit(self):
        self.strategy.config.ex_pools = "local_vstorage"
        pools = self.strategy.get_pools(self.m_cinder)
        self.strategy.source_pools, self.strategy.dest_pools = (
            self.strategy.group_pools(pools, 0.50)
        )
        target_pool = self.strategy.retype_fit(self.fake_vol1, 0.50)
        self.assertIsNotNone(target_pool)

        target_pool = self.strategy.retype_fit(self.fake_vol2, 0.50)
        self.assertIsNone(target_pool)

        target_pool = self.strategy.retype_fit(self.fake_vol3, 0.50)
        self.assertIsNotNone(target_pool)

        target_pool = self.strategy.retype_fit(self.fake_vol5, 0.60)
        self.assertIsNone(target_pool)

    def test_get_actions_respects_allocated_capacity_for_retypes(self):
        self.fake_pool1.free_capacity_gb = 90.0
        self.fake_pool1.allocated_capacity_gb = 95.0
        self.fake_pool2.free_capacity_gb = 10.0
        self.strategy.dest_pools = [self.fake_pool1]
        volumes = [
            self.create_openstacksdk_volume(
                id=f'922d4762-0bc5-4b30-9cb9-48ab644dd86{i}',
                size=4,
                volume_type='type2',
                host=self.fake_pool2.name,
            )
            for i in (1, 2)
        ]

        retypes, migrations = self.strategy.get_actions(
            self.fake_pool2, volumes, 0.80
        )

        self.assertEqual({volumes[0].id: 'type1'}, retypes)
        self.assertEqual({}, migrations)
        self.assertEqual(99.0, self.fake_pool1.allocated_capacity_gb)
        self.assertEqual(86.0, self.fake_pool1.free_capacity_gb)

    def test_get_actions_respects_allocated_capacity_for_migrations(self):
        self.fake_pool1.free_capacity_gb = 90.0
        self.fake_pool1.allocated_capacity_gb = 95.0
        self.fake_pool2.free_capacity_gb = 10.0
        self.strategy.dest_pools = [self.fake_pool1]
        volumes = [
            self.create_openstacksdk_volume(
                id=f'922d4762-0bc5-4b30-9cb9-48ab644dd86{i}',
                size=4,
                volume_type=None,
                host=self.fake_pool2.name,
            )
            for i in (1, 2)
        ]

        retypes, migrations = self.strategy.get_actions(
            self.fake_pool2, volumes, 0.80
        )

        self.assertEqual({}, retypes)
        self.assertEqual({volumes[0].id: self.fake_pool1.name}, migrations)
        self.assertEqual(99.0, self.fake_pool1.allocated_capacity_gb)

    def test_execute(self):
        self.strategy.input_parameters.update({'volume_threshold': 45.0})
        self.strategy.config.ex_pools = "local_vstorage"
        solution = self.strategy.execute()
        self.assertEqual(len(solution.actions), 1)

        self.fake_pool1.free_capacity_gb = 60.0
        self.fake_pool1.allocated_capacity_gb = 90.0
        self.strategy.input_parameters.update({'volume_threshold': 50.0})
        solution = self.strategy.execute()
        self.assertEqual(len(solution.actions), 2)

        self.fake_pool1.free_capacity_gb = 60.0
        self.fake_pool1.allocated_capacity_gb = 90.0
        self.strategy.input_parameters.update({'volume_threshold': 60.0})

        solution = self.strategy.execute()
        self.assertEqual(len(solution.actions), 2)
