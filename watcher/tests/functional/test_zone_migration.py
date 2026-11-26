# Licensed under the Apache License, Version 2.0 (the "License"); you may
# not use this file except in compliance with the License. You may obtain
# a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
# WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
# License for the specific language governing permissions and limitations
# under the License.

"""Functional tests for the zone_migration strategy.

Tests that the strategy coordinates compute and storage migrations
for hardware maintenance.  Requires both the Nova/Placement emulator
(for compute topology) and the Cinder emulator (for storage topology).

The zone_migration strategy uses two data models (compute + storage)
and two helpers (NovaHelper + CinderHelper) to generate ``migrate``
(live/cold instance migration) and ``volume_migrate`` (volume
migrate/retype) actions.
"""

import copy

from watcher.tests.functional import base
from watcher.tests.functional import topology


# Compute topology
#
# 2 compute nodes with an aggregate containing both (required so
# the model builder sees them in scope).
#
# Instances on compute-src:
#   vm-active: ACTIVE (live-migratable)
#   vm-stopped: SHUTOFF (cold-migratable)
#   vm-attached: ACTIVE with an attached volume

COMPUTE_TOPOLOGY = topology.ComputeTopology(
    compute_nodes=[
        topology.ComputeNode(
            uuid='aaaa0001-0000-0000-0000-000000000001', hostname='compute-src'
        ),
        topology.ComputeNode(
            uuid='aaaa0002-0000-0000-0000-000000000002', hostname='compute-dst'
        ),
    ],
    instances=[
        topology.Instance(
            uuid='bbbb0001-0000-0000-0000-000000000001',
            name='vm-active',
            host='compute-src',
            state='active',
            project_id=topology.DEFAULT_PROJECT_ID,
        ),
        topology.Instance(
            uuid='bbbb0002-0000-0000-0000-000000000002',
            name='vm-stopped',
            host='compute-src',
            state='stopped',
            project_id=topology.DEFAULT_PROJECT_ID,
        ),
        topology.Instance(
            uuid='bbbb0003-0000-0000-0000-000000000003',
            name='vm-attached',
            host='compute-src',
            state='active',
            project_id=topology.DEFAULT_PROJECT_ID,
            volumes_attached=[{'id': 'cccc0001-0000-0000-0000-000000000001'}],
        ),
    ],
    aggregates=[
        topology.Aggregate(
            id=1, name='all-hosts', hosts=['compute-src', 'compute-dst']
        )
    ],
)

# Topology for scoped tests — 2 compute nodes, 2 aggregates, 2 instances.
# Simpler than the main topology to make scope effects clear.

SCOPED_COMPUTE_TOPOLOGY = topology.ComputeTopology(
    compute_nodes=[
        topology.ComputeNode(
            uuid='aaaa0001-0000-0000-0000-000000000001', hostname='compute-src'
        ),
        topology.ComputeNode(
            uuid='aaaa0002-0000-0000-0000-000000000002', hostname='compute-dst'
        ),
    ],
    instances=[
        topology.Instance(
            uuid='bbbb0001-0000-0000-0000-000000000001',
            name='vm-active',
            host='compute-src',
            state='active',
            project_id=topology.DEFAULT_PROJECT_ID,
        ),
        topology.Instance(
            uuid='bbbb0002-0000-0000-0000-000000000002',
            name='vm-stopped',
            host='compute-src',
            state='stopped',
            project_id=topology.DEFAULT_PROJECT_ID,
        ),
    ],
    aggregates=[
        topology.Aggregate(
            id=1, name='all-hosts', hosts=['compute-src', 'compute-dst']
        )
    ],
)

# Storage topology
#
# 2 storage nodes, 2 pools, 2 volume types (one per backend).
# Volumes on the source pool:
#   vol-attached: in-use, attached to vm-attached, on source pool
#   vol-free: available, not attached, on source pool
#   vol-dst: available, on destination pool (not a migration target)
#   vol-compatible-type: available, cross-compatible, on source pool

STORAGE_TOPOLOGY = topology.StorageTopology(
    storage_nodes=[
        topology.StorageNode(host='storage-src@backend1'),
        topology.StorageNode(host='storage-dst@backend2'),
    ],
    pools=[
        topology.Pool(
            name='storage-src@backend1#pool1',
            total_capacity_gb=1000,
            free_capacity_gb=800,
            provisioned_capacity_gb=200,
            allocated_capacity_gb=200,
            total_volumes=3,
            volume_backend_name='backend1',
        ),
        topology.Pool(
            name='storage-dst@backend2#pool1',
            total_capacity_gb=1000,
            free_capacity_gb=900,
            provisioned_capacity_gb=100,
            allocated_capacity_gb=100,
            total_volumes=1,
            volume_backend_name='backend2',
        ),
    ],
    volume_types=[
        topology.VolumeType(
            id='dddd0001-0000-0000-0000-000000000001',
            name='type1',
            extra_specs={'volume_backend_name': 'backend1'},
        ),
        topology.VolumeType(
            id='dddd0002-0000-0000-0000-000000000002',
            name='type2',
            extra_specs={'volume_backend_name': 'backend2'},
        ),
        topology.VolumeType(
            id='dddd0003-0000-0000-0000-000000000003', name='cross-compatible'
        ),
    ],
    volumes=[
        topology.Volume(
            id='cccc0001-0000-0000-0000-000000000001',
            name='vol-attached',
            size=50,
            status='in-use',
            volume_type='type1',
            host='storage-src@backend1#pool1',
            project_id=topology.DEFAULT_PROJECT_ID,
            attachments=[
                {
                    'server_id': 'bbbb0003-0000-0000-0000-000000000003',
                    'attachment_id': 'att-0001',
                }
            ],
        ),
        topology.Volume(
            id='cccc0002-0000-0000-0000-000000000002',
            name='vol-free',
            size=100,
            status='available',
            volume_type='type1',
            host='storage-src@backend1#pool1',
            project_id=topology.DEFAULT_PROJECT_ID,
        ),
        topology.Volume(
            id='cccc0003-0000-0000-0000-000000000003',
            name='vol-dst',
            size=50,
            status='available',
            volume_type='type2',
            host='storage-dst@backend2#pool1',
            project_id=topology.DEFAULT_PROJECT_ID,
        ),
        topology.Volume(
            id='cccc0004-0000-0000-0000-000000000004',
            name='vol-compatible-type',
            size=75,
            status='available',
            volume_type='cross-compatible',
            host='storage-src@backend1#pool1',
            project_id=topology.DEFAULT_PROJECT_ID,
        ),
    ],
)

# Ceph Storage topology
#
# Similar topology but simulates the capacity attributes
# included in Cinder API responses for Ceph backend

STORAGE_TOPOLOGY_CEPH = topology.StorageTopology(
    storage_nodes=[
        topology.StorageNode(host='host1@ceph1'),
        topology.StorageNode(host='host2@ceph2'),
    ],
    pools=[
        topology.Pool(
            name='host1@ceph1#ceph1',
            total_capacity_gb=1000,
            free_capacity_gb=800,
            allocated_capacity_gb=200,
            volume_backend_name='backend1',
        ),
        topology.Pool(
            name='host2@ceph2#ceph2',
            total_capacity_gb=1000,
            free_capacity_gb=900,
            provisioned_capacity_gb=100,
            allocated_capacity_gb=100,
            total_volumes=1,
            volume_backend_name='backend2',
        ),
    ],
    volume_types=[
        topology.VolumeType(
            id='dddd0001-0000-0000-0000-000000000001',
            name='ceph1',
            extra_specs={'volume_backend_name': 'backend1'},
        ),
        topology.VolumeType(
            id='dddd0002-0000-0000-0000-000000000002',
            name='ceph2',
            extra_specs={'volume_backend_name': 'backend2'},
        ),
        topology.VolumeType(
            id='dddd0003-0000-0000-0000-000000000003', name='cross-compatible'
        ),
    ],
    volumes=[
        topology.Volume(
            id='cccc0001-0000-0000-0000-000000000001',
            name='vol-attached',
            size=50,
            status='in-use',
            volume_type='ceph1',
            host='host1@ceph1#ceph1',
            project_id=topology.DEFAULT_PROJECT_ID,
            attachments=[
                {
                    'server_id': 'bbbb0003-0000-0000-0000-000000000003',
                    'attachment_id': 'att-0001',
                }
            ],
        ),
        topology.Volume(
            id='cccc0002-0000-0000-0000-000000000002',
            name='vol-free',
            size=100,
            status='available',
            volume_type='ceph1',
            host='host1@ceph1#ceph1',
            project_id=topology.DEFAULT_PROJECT_ID,
        ),
        topology.Volume(
            id='cccc0003-0000-0000-0000-000000000003',
            name='vol-dst',
            size=50,
            status='available',
            volume_type='ceph2',
            host='host2@ceph2#ceph2',
            project_id=topology.DEFAULT_PROJECT_ID,
        ),
        topology.Volume(
            id='cccc0004-0000-0000-0000-000000000004',
            name='vol-compatible-type',
            size=75,
            status='available',
            volume_type='cross-compatible',
            host='host1@ceph1#ceph1',
            project_id=topology.DEFAULT_PROJECT_ID,
        ),
    ],
)


class TestZoneMigration(base.WatcherFunctionalTestCase):
    """Tests for the zone_migration strategy with Cinder + Nova."""

    COMPUTE_TOPOLOGY = COMPUTE_TOPOLOGY
    STORAGE_TOPOLOGY = STORAGE_TOPOLOGY

    def setUp(self):
        super().setUp()
        self._template_counter = 0

    def _run_scoped_audit(self, scope, parameters):
        """Create a zone_migration audit with scope and return results.

        Scope must be set on an AuditTemplate because the Audit API
        has ``scope`` as readonly.  The audit inherits scope from
        the template.

        Returns (actions, action_plan).
        """
        self._template_counter += 1
        template_name = 'scoped-zm-%s-%d' % (self.id(), self._template_counter)

        resp = self.admin_api.post(
            '/audit_templates',
            {
                'name': template_name,
                'goal': 'hardware_maintenance',
                'strategy': 'zone_migration',
                'scope': scope,
            },
        )
        self.assertEqual(
            201,
            resp.status_code,
            'Failed to create audit template: %s' % resp.text,
        )
        template_uuid = resp.json()['uuid']

        resp = self.admin_api.post(
            '/audits',
            {
                'audit_type': 'ONESHOT',
                'audit_template_uuid': template_uuid,
                'parameters': parameters,
            },
        )
        self.assertEqual(
            201, resp.status_code, 'Failed to create audit: %s' % resp.text
        )
        audit_uuid = resp.json()['uuid']

        self._wait_for_audit_state(audit_uuid, 'SUCCEEDED')

        resp = self.admin_api.get('/action_plans?audit_uuid=%s' % audit_uuid)
        action_plans = resp.json()['action_plans']
        self.assertEqual(1, len(action_plans))

        ap_uuid = action_plans[0]['uuid']
        ap = self.admin_api.get('/action_plans/%s' % ap_uuid).json()

        resp = self.admin_api.get('/actions?action_plan_uuid=%s' % ap_uuid)
        raw_actions = resp.json()['actions']

        details = []
        for action in raw_actions:
            detail = self.admin_api.get('/actions/%s' % action['uuid']).json()
            details.append(detail)

        return details, ap

    def _run_audit(self, parameters):
        """Create a zone_migration audit and return (actions, action_plan)."""
        resp = self.admin_api.post(
            '/audits',
            {
                'audit_type': 'ONESHOT',
                'goal': 'hardware_maintenance',
                'strategy': 'zone_migration',
                'parameters': parameters,
            },
        )
        self.assertEqual(
            201, resp.status_code, 'Failed to create audit: %s' % resp.text
        )
        audit_uuid = resp.json()['uuid']

        self._wait_for_audit_state(audit_uuid, 'SUCCEEDED')

        resp = self.admin_api.get('/action_plans?audit_uuid=%s' % audit_uuid)
        action_plans = resp.json()['action_plans']
        self.assertEqual(1, len(action_plans))

        ap_uuid = action_plans[0]['uuid']
        ap = self.admin_api.get('/action_plans/%s' % ap_uuid).json()

        resp = self.admin_api.get('/actions?action_plan_uuid=%s' % ap_uuid)
        raw_actions = resp.json()['actions']

        details = []
        for action in raw_actions:
            detail = self.admin_api.get('/actions/%s' % action['uuid']).json()
            details.append(detail)

        return details, ap

    def _assert_efficacy_indicators(
        self,
        ap,
        planned_live=0,
        planned_cold=0,
        planned_volume=0,
        live=None,
        cold=None,
        volume=None,
    ):
        """Assert efficacy indicators on the action plan.

        :param planned_live: Expected planned_live_migrate_instance_count.
        :param planned_cold: Expected planned_cold_migrate_instance_count.
        :param planned_volume: Expected planned_volume_migrate_count.
        :param live: Expected live_migrate_instance_count (defaults to
            planned_live — they differ only when parallel limits truncate).
        :param cold: Expected cold_migrate_instance_count (same default).
        :param volume: Expected volume_migrate_count (same default).
        """
        if live is None:
            live = planned_live
        if cold is None:
            cold = planned_cold
        if volume is None:
            volume = planned_volume

        indicators = {
            ei['name']: ei['value'] for ei in ap.get('efficacy_indicators', [])
        }
        self.assertEqual(
            float(live), indicators['live_migrate_instance_count']
        )
        self.assertEqual(
            float(planned_live),
            indicators['planned_live_migrate_instance_count'],
        )
        self.assertEqual(
            float(cold), indicators['cold_migrate_instance_count']
        )
        self.assertEqual(
            float(planned_cold),
            indicators['planned_cold_migrate_instance_count'],
        )
        self.assertEqual(float(volume), indicators['volume_migrate_count'])
        self.assertEqual(
            float(planned_volume), indicators['planned_volume_migrate_count']
        )

    def _get_nova_service(self, hostname):
        """Return the Nova emulator service record for *hostname*."""
        services = self.env.nova_fixture.nova_emulator.services.values()
        for service in services:
            if service['host'] == hostname:
                return service
        self.fail('No nova-compute service found for host %s' % hostname)

    def test_volume_migrate(self):
        """Volume migration when src/dst pools share the same type.

        Configures storage_pools with src_pool→dst_pool (no src_type).
        All volumes on the source pool are migrated regardless of type.
        Expects volume_migrate actions with migration_type=migrate.
        """
        actions, ap = self._run_audit(
            {
                'storage_pools': [
                    {
                        'src_pool': 'storage-src@backend1#pool1',
                        'dst_pool': 'storage-dst@backend2#pool1',
                    }
                ],
                'parallel_total': 6,
                'parallel_per_pool': 4,
                'parallel_per_node': 2,
            }
        )

        vol_actions = [
            a for a in actions if a['action_type'] == 'volume_migrate'
        ]
        self.assertEqual(3, len(vol_actions))

        self._assert_action(
            vol_actions,
            'volume_migrate',
            resource_name='vol-attached',
            migration_type='migrate',
            destination_node='storage-dst@backend2#pool1',
        )

        self._assert_action(
            vol_actions,
            'volume_migrate',
            resource_name='vol-free',
            migration_type='migrate',
            destination_node='storage-dst@backend2#pool1',
        )

        self._assert_action(
            vol_actions,
            'volume_migrate',
            resource_name='vol-compatible-type',
            migration_type='migrate',
            destination_node='storage-dst@backend2#pool1',
        )

        self.assertEqual('RECOMMENDED', ap['state'])
        self._assert_efficacy_indicators(ap, planned_volume=3)

    def test_volume_migrate_ceph(self):
        """Volume migration when src/dst pools share the same type with ceph.

        Configures storage_pools with src_pool→dst_pool (no src_type).
        All volumes on the source pool are migrated regardless of type.
        Expects volume_migrate actions with migration_type=migrate.
        """

        self.load_storage_topology(STORAGE_TOPOLOGY_CEPH)

        actions, ap = self._run_audit(
            {
                'storage_pools': [
                    {
                        'src_pool': 'host1@ceph1#ceph1',
                        'dst_pool': 'host2@ceph2#ceph2',
                    }
                ],
                'parallel_total': 6,
                'parallel_per_pool': 4,
                'parallel_per_node': 2,
            }
        )

        vol_actions = [
            a for a in actions if a['action_type'] == 'volume_migrate'
        ]
        self.assertEqual(3, len(vol_actions))

        self._assert_action(
            vol_actions,
            'volume_migrate',
            resource_name='vol-attached',
            migration_type='migrate',
            destination_node='host2@ceph2#ceph2',
        )

        self._assert_action(
            vol_actions,
            'volume_migrate',
            resource_name='vol-free',
            migration_type='migrate',
            destination_node='host2@ceph2#ceph2',
        )

        self._assert_action(
            vol_actions,
            'volume_migrate',
            resource_name='vol-compatible-type',
            migration_type='migrate',
            destination_node='host2@ceph2#ceph2',
        )

        self.assertEqual('RECOMMENDED', ap['state'])
        self._assert_efficacy_indicators(ap, planned_volume=3)

    def test_volume_retype(self):
        """Volume retype when src_type differs from dst_type.

        Configures storage_pools with src_pool + dst_type (no dst_pool).
        Expects volume_migrate actions with migration_type=retype.
        """
        actions, ap = self._run_audit(
            {
                'storage_pools': [
                    {
                        'src_pool': 'storage-src@backend1#pool1',
                        'src_type': 'type1',
                        'dst_type': 'type2',
                    }
                ],
                'parallel_total': 6,
                'parallel_per_pool': 2,
                'parallel_per_node': 2,
            }
        )

        vol_actions = [
            a for a in actions if a['action_type'] == 'volume_migrate'
        ]
        self.assertEqual(2, len(vol_actions))

        self._assert_action(
            vol_actions,
            'volume_migrate',
            resource_name='vol-attached',
            migration_type='retype',
            destination_type='type2',
        )

        self._assert_action(
            vol_actions,
            'volume_migrate',
            resource_name='vol-free',
            migration_type='retype',
            destination_type='type2',
        )

        self.assertEqual('RECOMMENDED', ap['state'])
        self._assert_efficacy_indicators(ap, planned_volume=2)

        # Execute the action plan — retype does not validate backend
        # compatibility, so execution should succeed.
        ap = self._execute_action_plan(ap['uuid'])
        self.assertEqual('SUCCEEDED', ap['state'])

    def test_volume_retype_ceph(self):
        """Volume retype when src_type differs from dst_type in ceph bckends

        Configures storage_pools with src_pool + dst_type (no dst_pool).
        Expects volume_migrate actions with migration_type=retype.
        """

        self.load_storage_topology(STORAGE_TOPOLOGY_CEPH)

        actions, ap = self._run_audit(
            {
                'storage_pools': [
                    {
                        'src_pool': 'host1@ceph1#ceph1',
                        'src_type': 'ceph1',
                        'dst_type': 'ceph2',
                    }
                ],
                'parallel_total': 6,
                'parallel_per_pool': 2,
                'parallel_per_node': 2,
            }
        )

        vol_actions = [
            a for a in actions if a['action_type'] == 'volume_migrate'
        ]
        self.assertEqual(2, len(vol_actions))

        self._assert_action(
            vol_actions,
            'volume_migrate',
            resource_name='vol-attached',
            migration_type='retype',
            destination_type='ceph2',
        )

        self._assert_action(
            vol_actions,
            'volume_migrate',
            resource_name='vol-free',
            migration_type='retype',
            destination_type='ceph2',
        )

        self.assertEqual('RECOMMENDED', ap['state'])
        self._assert_efficacy_indicators(ap, planned_volume=2)

        # Execute the action plan — retype does not validate backend
        # compatibility, so execution should succeed.
        ap = self._execute_action_plan(ap['uuid'])
        self.assertEqual('SUCCEEDED', ap['state'])

    def test_volume_migrate_with_src_type_filter(self):
        """src_type filters which volumes are migrated from a pool.

        When src_type is specified alongside dst_pool, only volumes
        whose volume_type matches src_type are migrated. vol-free
        and vol-attached are type1, vol-compatible-type is
        cross-compatible — all on the same source pool. With
        src_type=type1, only the type1 volumes should be migrated.
        """
        actions, ap = self._run_audit(
            {
                'storage_pools': [
                    {
                        'src_pool': 'storage-src@backend1#pool1',
                        'src_type': 'type1',
                        'dst_pool': 'storage-dst@backend2#pool1',
                    }
                ],
                'parallel_total': 6,
                'parallel_per_pool': 4,
                'parallel_per_node': 2,
            }
        )

        vol_actions = [
            a for a in actions if a['action_type'] == 'volume_migrate'
        ]

        self.assertEqual(2, len(vol_actions))

        self._assert_action(
            vol_actions,
            'volume_migrate',
            resource_name='vol-attached',
            migration_type='migrate',
            destination_node='storage-dst@backend2#pool1',
        )

        self._assert_action(
            vol_actions,
            'volume_migrate',
            resource_name='vol-free',
            migration_type='migrate',
            destination_node='storage-dst@backend2#pool1',
        )
        self.assertEqual('RECOMMENDED', ap['state'])
        self._assert_efficacy_indicators(ap, planned_volume=2)

    def test_instance_live_migration(self):
        """Active instance is live-migrated to the destination node."""
        # Use only the active instance (not stopped, not attached)
        self.load_topology(
            topology.ComputeTopology(
                compute_nodes=COMPUTE_TOPOLOGY.compute_nodes,
                instances=[COMPUTE_TOPOLOGY.instances[0]],
                aggregates=COMPUTE_TOPOLOGY.aggregates,
            )
        )

        actions, ap = self._run_audit(
            {
                'compute_nodes': [
                    {'src_node': 'compute-src', 'dst_node': 'compute-dst'}
                ],
                'parallel_total': 6,
                'parallel_per_pool': 2,
                'parallel_per_node': 2,
            }
        )

        migrate_actions = [a for a in actions if a['action_type'] == 'migrate']
        self.assertEqual(1, len(migrate_actions))

        self._assert_action(
            migrate_actions,
            'migrate',
            resource_name='vm-active',
            migration_type='live',
            destination_node='compute-dst',
            source_node='compute-src',
        )
        self.assertEqual('RECOMMENDED', ap['state'])
        self._assert_efficacy_indicators(ap, planned_live=1)

        # Execute the action plan — Nova emulator handles
        # os-migrateLive by moving the server to the destination host.
        ap = self._execute_action_plan(ap['uuid'])
        self.assertEqual('SUCCEEDED', ap['state'])

    def test_instance_cold_migration(self):
        """Stopped instance is cold-migrated to the destination node."""
        # Use only the stopped instance
        self.load_topology(
            topology.ComputeTopology(
                compute_nodes=COMPUTE_TOPOLOGY.compute_nodes,
                instances=[COMPUTE_TOPOLOGY.instances[1]],
                aggregates=COMPUTE_TOPOLOGY.aggregates,
            )
        )

        actions, ap = self._run_audit(
            {
                'compute_nodes': [
                    {'src_node': 'compute-src', 'dst_node': 'compute-dst'}
                ],
                'parallel_total': 6,
                'parallel_per_pool': 2,
                'parallel_per_node': 2,
            }
        )

        migrate_actions = [a for a in actions if a['action_type'] == 'migrate']
        self.assertEqual(1, len(migrate_actions))

        self._assert_action(
            migrate_actions,
            'migrate',
            resource_name='vm-stopped',
            migration_type='cold',
            destination_node='compute-dst',
        )

        self.assertEqual('RECOMMENDED', ap['state'])
        self._assert_efficacy_indicators(ap, planned_cold=1)

        # Execute — Nova emulator handles migrate + confirmResize,
        # restoring SHUTOFF status after confirmation.
        ap = self._execute_action_plan(ap['uuid'])
        self.assertEqual('SUCCEEDED', ap['state'])

    def test_error_instance_does_not_consume_migration_slot(self):
        """An error instance must not use the only parallel slot.

        Bug 2192753: with parallel_total=1, an instance that cannot
        migrate was counted and the later active instance was omitted.
        The error instance is placed first, matching the bug reproducer.
        """
        scoped = copy.deepcopy(SCOPED_COMPUTE_TOPOLOGY)
        scoped.instances[1].state = 'error'
        scoped.instances.reverse()
        self.load_topology(scoped)

        actions, ap = self._run_audit(
            {
                'compute_nodes': [
                    {'src_node': 'compute-src', 'dst_node': 'compute-dst'}
                ],
                'parallel_total': 1,
                'parallel_per_node': 4,
            }
        )

        migrate_actions = [a for a in actions if a['action_type'] == 'migrate']
        self.assertEqual(1, len(migrate_actions))
        self._assert_action(
            migrate_actions,
            'migrate',
            resource_name='vm-active',
            migration_type='live',
            destination_node='compute-dst',
            source_node='compute-src',
        )
        self.assertEqual('RECOMMENDED', ap['state'])
        self._assert_efficacy_indicators(ap, planned_live=1)

    def test_disable_source_services(self):
        """disable_source_services disables the source before migrating.

        With disable_source_services=True the strategy emits one
        change_nova_service_state action for the source node, and the
        WeightPlanner schedules it before the instance migrations.
        """
        self.load_topology(
            topology.ComputeTopology(
                compute_nodes=COMPUTE_TOPOLOGY.compute_nodes,
                instances=[COMPUTE_TOPOLOGY.instances[0]],
                aggregates=COMPUTE_TOPOLOGY.aggregates,
            )
        )

        actions, ap = self._run_audit(
            {
                'compute_nodes': [
                    {
                        'src_node': 'compute-src',
                        'dst_node': 'compute-dst',
                        'disable_source_services': True,
                    }
                ],
                'parallel_total': 6,
                'parallel_per_pool': 2,
                'parallel_per_node': 2,
            }
        )

        # 1 disable + 1 migration = 2 actions
        self.assertEqual(2, len(actions))

        disable = self._assert_action(
            actions,
            'change_nova_service_state',
            resource_name='compute-src',
            resource_id=COMPUTE_TOPOLOGY.compute_nodes[0].uuid,
            state='disabled',
            disabled_reason='watcher_maintenance',
        )

        migrate = self._assert_action(
            actions,
            'migrate',
            resource_name='vm-active',
            migration_type='live',
            destination_node='compute-dst',
            source_node='compute-src',
        )

        self.assertEqual([], disable['parents'])
        # The migration depends on the disable action
        self.assertEqual([disable['uuid']], migrate['parents'])

        self.assertEqual('RECOMMENDED', ap['state'])
        self._assert_efficacy_indicators(ap, planned_live=1)

        ap = self._execute_action_plan(ap['uuid'])
        self.assertEqual('SUCCEEDED', ap['state'])

        service = self._get_nova_service('compute-src')
        self.assertEqual('disabled', service['status'])
        self.assertEqual('watcher_maintenance', service['disabled_reason'])

        emulator = self.env.nova_fixture.nova_emulator
        server = emulator.servers[COMPUTE_TOPOLOGY.instances[0].uuid]
        self.assertEqual('compute-dst', server['OS-EXT-SRV-ATTR:host'])

    def test_disable_source_services_off_by_default(self):
        """Omitting disable_source_services leaves the service enabled."""
        self.load_topology(
            topology.ComputeTopology(
                compute_nodes=COMPUTE_TOPOLOGY.compute_nodes,
                instances=[COMPUTE_TOPOLOGY.instances[0]],
                aggregates=COMPUTE_TOPOLOGY.aggregates,
            )
        )

        actions, ap = self._run_audit(
            {
                'compute_nodes': [
                    {'src_node': 'compute-src', 'dst_node': 'compute-dst'}
                ],
                'parallel_total': 6,
                'parallel_per_pool': 2,
                'parallel_per_node': 2,
            }
        )

        self.assertEqual(['migrate'], [a['action_type'] for a in actions])
        self.assertEqual(
            'enabled', self._get_nova_service('compute-src')['status']
        )

        ap = self._execute_action_plan(ap['uuid'])
        self.assertEqual('SUCCEEDED', ap['state'])
        self.assertEqual(
            'enabled', self._get_nova_service('compute-src')['status']
        )

    def test_disable_source_services_already_disabled(self):
        """A node that is already disabled is not disabled again."""
        compute_topology = copy.deepcopy(COMPUTE_TOPOLOGY)
        compute_topology.instances = [compute_topology.instances[0]]
        compute_topology.update_compute(
            'compute-src',
            status='disabled',
            disabled_reason='manual maintenance',
        )
        self.load_topology(compute_topology)

        actions, ap = self._run_audit(
            {
                'compute_nodes': [
                    {
                        'src_node': 'compute-src',
                        'dst_node': 'compute-dst',
                        'disable_source_services': True,
                    }
                ],
                'parallel_total': 6,
                'parallel_per_pool': 2,
                'parallel_per_node': 2,
            }
        )

        self.assertEqual(['migrate'], [a['action_type'] for a in actions])
        self._assert_action(
            actions,
            'migrate',
            resource_name='vm-active',
            migration_type='live',
            destination_node='compute-dst',
            source_node='compute-src',
        )
        self._assert_efficacy_indicators(ap, planned_live=1)

        ap = self._execute_action_plan(ap['uuid'])
        self.assertEqual('SUCCEEDED', ap['state'])
        service = self._get_nova_service('compute-src')
        self.assertEqual('disabled', service['status'])
        self.assertEqual('manual maintenance', service['disabled_reason'])

    def test_disable_source_services_duplicate_entries(self):
        """A source node listed twice is disabled only once."""
        compute_topology = (
            topology.ComputeTopology()
            .add_computes(count=2)
            .add_instances(computes=['compute-1'], count=2, vcpus=1)
        )
        self.load_topology(compute_topology)

        actions, ap = self._run_audit(
            {
                'compute_nodes': [
                    {
                        'src_node': 'compute-1',
                        'dst_node': 'compute-2',
                        'disable_source_services': True,
                    },
                    {'src_node': 'compute-1', 'disable_source_services': True},
                ],
                'parallel_total': 6,
                'parallel_per_pool': 2,
                'parallel_per_node': 3,
            }
        )

        disable_actions = [
            a
            for a in actions
            if a['action_type'] == 'change_nova_service_state'
        ]
        migrate_actions = [a for a in actions if a['action_type'] == 'migrate']
        self.assertEqual(1, len(disable_actions))
        self.assertEqual(2, len(migrate_actions))
        self.assertEqual(
            compute_topology.compute_nodes[0].uuid,
            disable_actions[0]['input_parameters']['resource_id'],
        )

        self.assertEqual('RECOMMENDED', ap['state'])

    def test_disable_source_services_counts_parallel_per_node(self):
        """The disable action consumes a parallel_per_node slot.

        With parallel_per_node=2 and two instances on the source node,
        only one migrate action fits into the budget after the disable
        action.
        """
        compute_topology = (
            topology.ComputeTopology()
            .add_computes(count=2)
            .add_instances(computes=['compute-1'], count=2, vcpus=1)
        )
        self.load_topology(compute_topology)

        actions, ap = self._run_audit(
            {
                'compute_nodes': [
                    {
                        'src_node': 'compute-1',
                        'dst_node': 'compute-2',
                        'disable_source_services': True,
                    }
                ],
                'parallel_total': 6,
                'parallel_per_pool': 2,
                'parallel_per_node': 2,
            }
        )

        disable_actions = [
            a
            for a in actions
            if a['action_type'] == 'change_nova_service_state'
        ]
        migrate_actions = [a for a in actions if a['action_type'] == 'migrate']
        self.assertEqual(1, len(disable_actions))
        self.assertEqual(1, len(migrate_actions))
        self.assertEqual('RECOMMENDED', ap['state'])
        # 2 instances are eligible, but only 1 is planned
        self._assert_efficacy_indicators(ap, planned_live=1, live=2)

    def test_disable_source_services_counts_parallel_total(self):
        """The disable action consumes the parallel_total budget.

        With parallel_total=1 the disable action is the only action in
        the plan, even though instances on the source node are eligible.
        """
        compute_topology = (
            topology.ComputeTopology()
            .add_computes(count=2)
            .add_instances(computes=['compute-1'], count=2, vcpus=1)
        )
        self.load_topology(compute_topology)

        actions, ap = self._run_audit(
            {
                'compute_nodes': [
                    {
                        'src_node': 'compute-1',
                        'dst_node': 'compute-2',
                        'disable_source_services': True,
                    }
                ],
                'parallel_total': 1,
                'parallel_per_pool': 2,
                'parallel_per_node': 2,
            }
        )

        self.assertEqual(
            ['change_nova_service_state'], [a['action_type'] for a in actions]
        )
        self.assertEqual('RECOMMENDED', ap['state'])
        # 2 instances are eligible, but none is planned
        self._assert_efficacy_indicators(ap, planned_live=0, live=2)

    def test_combined_compute_and_storage(self):
        """Both compute and storage migrations in a single audit.

        Configures both compute_nodes and storage_pools.  Expects
        migrate actions for instances AND volume_migrate actions
        for volumes.
        """
        actions, ap = self._run_audit(
            {
                'compute_nodes': [
                    {'src_node': 'compute-src', 'dst_node': 'compute-dst'}
                ],
                'storage_pools': [
                    {
                        'src_pool': 'storage-src@backend1#pool1',
                        'dst_pool': 'storage-dst@backend2#pool1',
                    }
                ],
                'parallel_total': 10,
                'parallel_per_pool': 4,
                'parallel_per_node': 4,
            }
        )

        self._assert_action(
            actions,
            'migrate',
            resource_name='vm-active',
            migration_type='live',
            destination_node='compute-dst',
        )
        self._assert_action(
            actions,
            'migrate',
            resource_name='vm-attached',
            migration_type='live',
            destination_node='compute-dst',
        )
        self._assert_action(
            actions,
            'migrate',
            resource_name='vm-stopped',
            migration_type='cold',
            destination_node='compute-dst',
        )
        self._assert_action(
            actions,
            'volume_migrate',
            migration_type='migrate',
            resource_name='vol-attached',
            destination_node='storage-dst@backend2#pool1',
        )
        self._assert_action(
            actions,
            'volume_migrate',
            migration_type='migrate',
            resource_name='vol-free',
            destination_node='storage-dst@backend2#pool1',
        )
        self._assert_action(
            actions,
            'volume_migrate',
            migration_type='migrate',
            resource_name='vol-compatible-type',
            destination_node='storage-dst@backend2#pool1',
        )

        # 2 active instances (vm-active + vm-attached) → 2 live,
        # 1 stopped (vm-stopped) → 1 cold, 3 volumes on src pool
        self._assert_efficacy_indicators(
            ap, planned_live=2, planned_cold=1, planned_volume=3
        )

    def test_with_attached_volume(self):
        """Attached volume triggers instance migration alongside.

        When with_attached_volume=True and the volume is attached to
        an instance that is also in the compute migration target list,
        the strategy should migrate both the volume and the instance.
        """
        actions, ap = self._run_audit(
            {
                'compute_nodes': [
                    {'src_node': 'compute-src', 'dst_node': 'compute-dst'}
                ],
                'storage_pools': [
                    {
                        'src_pool': 'storage-src@backend1#pool1',
                        'dst_pool': 'storage-dst@backend2#pool1',
                    }
                ],
                'with_attached_volume': True,
                'parallel_total': 10,
                'parallel_per_pool': 4,
                'parallel_per_node': 4,
            }
        )

        self._assert_action(
            actions,
            'migrate',
            resource_name='vm-active',
            migration_type='live',
            destination_node='compute-dst',
        )
        self._assert_action(
            actions,
            'migrate',
            resource_name='vm-attached',
            migration_type='live',
            destination_node='compute-dst',
        )
        self._assert_action(
            actions,
            'migrate',
            resource_name='vm-stopped',
            migration_type='cold',
            destination_node='compute-dst',
        )
        self._assert_action(
            actions,
            'volume_migrate',
            migration_type='migrate',
            resource_name='vol-attached',
            destination_node='storage-dst@backend2#pool1',
        )
        self._assert_action(
            actions,
            'volume_migrate',
            migration_type='migrate',
            resource_name='vol-free',
            destination_node='storage-dst@backend2#pool1',
        )
        self._assert_action(
            actions,
            'volume_migrate',
            migration_type='migrate',
            resource_name='vol-compatible-type',
            destination_node='storage-dst@backend2#pool1',
        )

        self.assertEqual('RECOMMENDED', ap['state'])
        self._assert_efficacy_indicators(
            ap, planned_live=2, planned_cold=1, planned_volume=3
        )

    def test_parallel_total_limit(self):
        """parallel_total limits the total number of actions generated.

        With parallel_total=1, only one action should be generated
        even though multiple volumes/instances are eligible.
        """
        actions, ap = self._run_audit(
            {
                'storage_pools': [
                    {
                        'src_pool': 'storage-src@backend1#pool1',
                        'dst_pool': 'storage-dst@backend2#pool1',
                    }
                ],
                'parallel_total': 1,
                'parallel_per_pool': 2,
                'parallel_per_node': 2,
            }
        )

        vol_actions = [
            a for a in actions if a['action_type'] == 'volume_migrate'
        ]
        self.assertEqual(1, len(vol_actions))
        self.assertEqual('RECOMMENDED', ap['state'])
        # 3 volumes eligible but only 1 planned due to parallel_total=1
        self._assert_efficacy_indicators(ap, planned_volume=1, volume=3)

    def test_parallel_total_with_attached_volume(self):
        """parallel_total caps the plan even with with_attached_volume.

        With parallel_total=1 and with_attached_volume=True, the volume
        action created for vol-attached must consume the only available
        slot. The attached instance (and every other target) must not
        be added on top of it. See LP#2192756.
        """
        actions, ap = self._run_audit(
            {
                'compute_nodes': [
                    {'src_node': 'compute-src', 'dst_node': 'compute-dst'}
                ],
                'storage_pools': [
                    {
                        'src_pool': 'storage-src@backend1#pool1',
                        'dst_pool': 'storage-dst@backend2#pool1',
                    }
                ],
                'with_attached_volume': True,
                'parallel_total': 1,
                'parallel_per_pool': 4,
                'parallel_per_node': 4,
            }
        )

        self.assertLessEqual(len(actions), 1)
        self.assertEqual(1, len(actions))
        self._assert_action(
            actions,
            'volume_migrate',
            resource_name='vol-attached',
            migration_type='migrate',
            destination_node='storage-dst@backend2#pool1',
        )

        self.assertEqual('RECOMMENDED', ap['state'])
        # All targets are still counted as eligible, but only the
        # volume action fits in the plan
        self._assert_efficacy_indicators(
            ap,
            planned_live=0,
            live=2,
            planned_cold=0,
            cold=1,
            planned_volume=1,
            volume=3,
        )

    def test_storage_model_built(self):
        """Verify the storage data model is built from Cinder emulator data.

        The Cinder collector should build a StorageModelRoot containing
        the expected storage nodes, pools, and volumes.
        """
        # Trigger model build by running a minimal audit
        self._run_audit(
            {
                'storage_pools': [
                    {
                        'src_pool': 'storage-src@backend1#pool1',
                        'dst_pool': 'storage-dst@backend2#pool1',
                    }
                ],
                'parallel_total': 6,
                'parallel_per_pool': 2,
                'parallel_per_node': 2,
            }
        )

        model = self.get_storage_data_model()
        self.assertIsNotNone(model)

        all_nodes = model.get_all_storage_nodes()
        node_hosts = {n.host for n in all_nodes.values()}
        self.assertIn('storage-src@backend1', node_hosts)
        self.assertIn('storage-dst@backend2', node_hosts)

        pool_names = set()
        for node in all_nodes.values():
            for pool in model.get_node_pools(node):
                pool_names.add(pool.name)
        self.assertIn('storage-src@backend1#pool1', pool_names)
        self.assertIn('storage-dst@backend2#pool1', pool_names)

        all_volumes = model.get_all_volumes()
        vol_uuids = set(all_volumes.keys())
        self.assertIn('cccc0001-0000-0000-0000-000000000001', vol_uuids)
        self.assertIn('cccc0002-0000-0000-0000-000000000002', vol_uuids)
        self.assertIn('cccc0003-0000-0000-0000-000000000003', vol_uuids)
        self.assertIn('cccc0004-0000-0000-0000-000000000004', vol_uuids)

    def test_storage_model_built_ceph(self):
        """Verify the storage data model is built from Cinder emulator data.

        The Cinder collector should build a StorageModelRoot containing
        the expected storage nodes, pools, and volumes with ceph simulated
        pools
        """
        # Trigger model build by running a minimal audit
        self.load_storage_topology(STORAGE_TOPOLOGY_CEPH)
        self._run_audit(
            {
                'storage_pools': [
                    {
                        'src_pool': 'host1@ceph1#ceph1',
                        'dst_pool': 'host2@ceph2#ceph2',
                    }
                ],
                'parallel_total': 6,
                'parallel_per_pool': 2,
                'parallel_per_node': 2,
            }
        )

        model = self.get_storage_data_model()
        self.assertIsNotNone(model)

        all_nodes = model.get_all_storage_nodes()
        node_hosts = {n.host for n in all_nodes.values()}
        self.assertIn('host1@ceph1', node_hosts)
        self.assertIn('host2@ceph2', node_hosts)

        pool_names = set()
        for node in all_nodes.values():
            for pool in model.get_node_pools(node):
                pool_names.add(pool.name)
        self.assertIn('host1@ceph1#ceph1', pool_names)
        self.assertIn('host2@ceph2#ceph2', pool_names)

        all_volumes = model.get_all_volumes()
        vol_uuids = set(all_volumes.keys())
        self.assertIn('cccc0001-0000-0000-0000-000000000001', vol_uuids)
        self.assertIn('cccc0002-0000-0000-0000-000000000002', vol_uuids)
        self.assertIn('cccc0003-0000-0000-0000-000000000003', vol_uuids)
        self.assertIn('cccc0004-0000-0000-0000-000000000004', vol_uuids)

    def test_no_targets_succeeds_with_empty_plan(self):
        """Audit with no matching targets still succeeds.

        When storage_pools references a pool that doesn't exist in the
        topology, no volumes match and the audit completes with an
        empty action plan (SUCCEEDED state, no RECOMMENDED).
        """
        resp = self.admin_api.post(
            '/audits',
            {
                'audit_type': 'ONESHOT',
                'goal': 'hardware_maintenance',
                'strategy': 'zone_migration',
                'parameters': {
                    'storage_pools': [
                        {
                            'src_pool': 'nonexistent@backend#pool',
                            'dst_pool': 'storage-dst@backend2#pool1',
                        }
                    ],
                    'parallel_total': 6,
                    'parallel_per_pool': 2,
                    'parallel_per_node': 2,
                },
            },
        )
        self.assertEqual(201, resp.status_code)
        audit_uuid = resp.json()['uuid']

        self._wait_for_audit_state(audit_uuid, 'SUCCEEDED')

        resp = self.admin_api.get('/action_plans?audit_uuid=%s' % audit_uuid)
        ap_uuid = resp.json()['action_plans'][0]['uuid']
        ap = self.admin_api.get('/action_plans/%s' % ap_uuid).json()
        self.assertEqual('SUCCEEDED', ap['state'])

        resp = self.admin_api.get('/actions?action_plan_uuid=%s' % ap_uuid)
        self.assertEqual(0, len(resp.json()['actions']))

    def test_execute_volume_migrate_incompatible_type(self):
        """Volume migrate fails when type extra_specs don't match dst pool.

        type1 has extra_specs volume_backend_name=backend1 but the
        destination pool's capabilities have volume_backend_name=backend2.
        cinder_helper.migrate() calls get_volume_types_for_pool() which
        uses _check_backend_matches_type() to verify compatibility.
        The mismatch causes the action to fail.
        """
        actions, ap = self._run_audit(
            {
                'storage_pools': [
                    {
                        'src_pool': 'storage-src@backend1#pool1',
                        'src_type': 'type1',
                        'dst_pool': 'storage-dst@backend2#pool1',
                    }
                ],
                'parallel_total': 6,
                'parallel_per_pool': 4,
                'parallel_per_node': 2,
            }
        )

        vol_actions = [
            a for a in actions if a['action_type'] == 'volume_migrate'
        ]
        self.assertEqual(2, len(vol_actions))
        self.assertEqual('RECOMMENDED', ap['state'])

        ap = self._execute_action_plan(ap['uuid'], expected_state='FAILED')
        self.assertEqual('FAILED', ap['state'])

    def test_execute_volume_migrate_compatible_type(self):
        """Volume pool-migrate succeeds when type matches dst pool.

        cross-compatible type has no extra_specs volume_backend_name
        so it's compatible with any destination pool. Only vol-compatible-type
        is selected via src_type filter, migrated to backend2 pool, and
        execution should succeed.
        """
        actions, ap = self._run_audit(
            {
                'storage_pools': [
                    {
                        'src_pool': 'storage-src@backend1#pool1',
                        'src_type': 'cross-compatible',
                        'dst_pool': 'storage-dst@backend2#pool1',
                    }
                ],
                'parallel_total': 6,
                'parallel_per_pool': 4,
                'parallel_per_node': 2,
            }
        )

        vol_actions = [
            a for a in actions if a['action_type'] == 'volume_migrate'
        ]
        self.assertEqual(1, len(vol_actions))

        self._assert_action(
            vol_actions,
            'volume_migrate',
            resource_name='vol-compatible-type',
            migration_type='migrate',
            destination_node='storage-dst@backend2#pool1',
        )

        self.assertEqual('RECOMMENDED', ap['state'])
        self._assert_efficacy_indicators(ap, planned_volume=1)

        ap = self._execute_action_plan(ap['uuid'])
        self.assertEqual('SUCCEEDED', ap['state'])

    def test_parallel_per_pool_limit(self):
        """parallel_per_pool limits actions per storage pool.

        Builds a storage topology entirely via the builder pattern:
        two pools sharing one volume type, with 10 volumes on the
        source pool.  With parallel_per_pool=8, only 8 volume_migrate
        actions should be generated even though all 10 volumes on the
        source pool are eligible.
        """
        storage_topology = (
            topology.StorageTopology()
            .add_storage_node('storage-src@backend1')
            .add_storage_node('storage-dst@backend2')
            .add_pool(
                'storage-src@backend1#pool1',
                total_capacity_gb=1000,
                free_capacity_gb=500,
                volume_backend_name='backend1',
            )
            .add_pool(
                'storage-dst@backend2#pool1',
                total_capacity_gb=1000,
                free_capacity_gb=1000,
                volume_backend_name='backend1',
            )
            .add_volume_type(
                'type1', extra_specs={'volume_backend_name': 'backend1'}
            )
            .add_volumes(
                pools=['storage-src@backend1#pool1'],
                count=10,
                volume_type='type1',
                project_id=topology.DEFAULT_PROJECT_ID,
            )
        )
        self.load_storage_topology(storage_topology)

        actions, ap = self._run_audit(
            {
                'storage_pools': [
                    {
                        'src_pool': 'storage-src@backend1#pool1',
                        'dst_pool': 'storage-dst@backend2#pool1',
                    }
                ],
                'parallel_total': 10,
                'parallel_per_pool': 8,
                'parallel_per_node': 2,
            }
        )

        vol_actions = [
            a for a in actions if a['action_type'] == 'volume_migrate'
        ]
        self.assertEqual(8, len(vol_actions))
        self.assertEqual('RECOMMENDED', ap['state'])
        # 10 eligible but only 8 planned due to per_pool limit
        self._assert_efficacy_indicators(ap, planned_volume=8, volume=10)

    def test_parallel_per_node_limit(self):
        """parallel_per_node limits actions per compute node.

        With parallel_per_node=1 and 3 instances on compute-src
        (vm-active, vm-stopped, vm-attached), only 1 migrate action
        should be generated even though parallel_total allows more.
        """
        actions, ap = self._run_audit(
            {
                'compute_nodes': [
                    {'src_node': 'compute-src', 'dst_node': 'compute-dst'}
                ],
                'parallel_total': 6,
                'parallel_per_pool': 2,
                'parallel_per_node': 1,
            }
        )

        migrate_actions = [a for a in actions if a['action_type'] == 'migrate']
        self.assertEqual(1, len(migrate_actions))
        self.assertEqual('RECOMMENDED', ap['state'])

    def test_parallel_total_unlimited(self):
        """parallel_total=-1 removes the total number of actions cap.

        Builds a storage topology with 10 volumes on a single source
        pool and sets parallel_total=-1 (no limit) with a
        parallel_per_pool high enough not to interfere.  All 10
        volumes are planned, whereas the default parallel_total of 6
        would truncate the plan to 6 actions.  Also verifies the audit
        API accepts -1 for the parameter (JSON schema minimum).
        """
        storage_topology = (
            topology.StorageTopology()
            .add_storage_node('storage-src@backend1')
            .add_storage_node('storage-dst@backend2')
            .add_pool(
                'storage-src@backend1#pool1',
                total_capacity_gb=1000,
                free_capacity_gb=500,
                volume_backend_name='backend',
            )
            .add_pool(
                'storage-dst@backend2#pool1',
                total_capacity_gb=1000,
                free_capacity_gb=1000,
                volume_backend_name='backend',
            )
            .add_volume_type(
                'type1', extra_specs={'volume_backend_name': 'backend'}
            )
            .add_volumes(
                pools=['storage-src@backend1#pool1'],
                count=10,
                volume_type='type1',
                size=10,
                project_id=topology.DEFAULT_PROJECT_ID,
            )
        )
        self.load_storage_topology(storage_topology)

        actions, ap = self._run_audit(
            {
                'storage_pools': [
                    {
                        'src_pool': 'storage-src@backend1#pool1',
                        'dst_pool': 'storage-dst@backend2#pool1',
                    }
                ],
                'parallel_total': -1,
                'parallel_per_pool': 10,
                'parallel_per_node': 2,
            }
        )

        vol_actions = [
            a for a in actions if a['action_type'] == 'volume_migrate'
        ]
        self.assertEqual(10, len(vol_actions))
        self.assertEqual('RECOMMENDED', ap['state'])
        # 10 eligible and none dropped: total and pool limits are no-ops
        self._assert_efficacy_indicators(ap, planned_volume=10, volume=10)

    def test_parallel_unlimited_drains_compute_node(self):
        """-1 for parallel_total and parallel_per_node drains a node.

        Builds a topology with 8 ACTIVE instances on compute-src and
        sets both parallel_total and parallel_per_node to -1 so no
        action is dropped by parallelism constraints.
        """
        compute_topology = topology.ComputeTopology(
            compute_nodes=list(COMPUTE_TOPOLOGY.compute_nodes),
            aggregates=[
                topology.Aggregate(
                    id=1,
                    name='all-hosts',
                    hosts=['compute-src', 'compute-dst'],
                )
            ],
        )
        compute_topology.add_instances(
            computes=['compute-src'],
            count=8,
            name_prefix='vm-drain',
            vcpus=1,
            memory=512,
            disk=1,
            state='active',
        )
        self.load_topology(compute_topology)

        actions, ap = self._run_audit(
            {
                'compute_nodes': [
                    {'src_node': 'compute-src', 'dst_node': 'compute-dst'}
                ],
                'parallel_total': -1,
                'parallel_per_pool': 2,
                'parallel_per_node': -1,
            }
        )

        migrate_actions = [a for a in actions if a['action_type'] == 'migrate']
        self.assertEqual(8, len(migrate_actions))
        self.assertEqual(
            {'vm-drain-%d' % i for i in range(1, 9)},
            {a['input_parameters']['resource_name'] for a in migrate_actions},
        )
        for action in migrate_actions:
            params = action['input_parameters']
            self.assertEqual('live', params['migration_type'])
            self.assertEqual('compute-dst', params['destination_node'])

        self.assertEqual('RECOMMENDED', ap['state'])
        self._assert_efficacy_indicators(ap, planned_live=8)

    def test_dst_node_omitted(self):
        """Omitting dst_node lets Nova auto-select the destination.

        When compute_nodes has src_node but no dst_node, the strategy
        generates a migrate action without destination_node in the
        parameters.  Nova picks the destination.
        """
        # Use only the active instance
        self.load_topology(
            topology.ComputeTopology(
                compute_nodes=COMPUTE_TOPOLOGY.compute_nodes,
                instances=[COMPUTE_TOPOLOGY.instances[0]],
                aggregates=COMPUTE_TOPOLOGY.aggregates,
            )
        )

        actions, ap = self._run_audit(
            {
                'compute_nodes': [{'src_node': 'compute-src'}],
                'parallel_total': 6,
                'parallel_per_pool': 2,
                'parallel_per_node': 2,
            }
        )

        migrate_actions = [a for a in actions if a['action_type'] == 'migrate']
        self.assertEqual(1, len(migrate_actions))

        params = migrate_actions[0]['input_parameters']
        self.assertNotIn('destination_node', params)
        self._assert_action(
            actions,
            'migrate',
            resource_name='vm-active',
            migration_type='live',
            source_node='compute-src',
        )

        self.assertEqual('RECOMMENDED', ap['state'])
        self._assert_efficacy_indicators(ap, planned_live=1)

        # Execute — Nova emulator auto-selects destination when
        # no host is specified in os-migrateLive.
        ap = self._execute_action_plan(ap['uuid'])
        self.assertEqual('SUCCEEDED', ap['state'])

    def test_with_attached_volume_instance_not_in_targets(self):
        """Attached instance is NOT migrated when its node is not a target.

        A third compute node is appended to a copy of the shared
        topology via the builder pattern (``add_computes()`` /
        ``add_instances()``), yielding ``compute-other-1`` hosting
        ``vm-other-1`` as the compute migration source.  vm-attached
        lives on compute-src which is NOT in compute_nodes.  Even
        though vol-attached is migrated and with_attached_volume=True,
        vm-attached should NOT be migrated because its server_id is
        not in instance_target_ids.  vm-other-1 IS migrated because
        it is on the compute source node.
        """
        compute_topology = topology.ComputeTopology(
            compute_nodes=list(COMPUTE_TOPOLOGY.compute_nodes),
            instances=list(COMPUTE_TOPOLOGY.instances),
            aggregates=[
                topology.Aggregate(
                    id=1,
                    name='all-hosts',
                    hosts=['compute-src', 'compute-dst', 'compute-other-1'],
                )
            ],
        )
        compute_topology.add_computes(count=1, hostname_prefix='compute-other')
        compute_topology.add_instances(
            computes=['compute-other-1'],
            count=1,
            name_prefix='vm-other',
            vcpus=2,
            memory=2048,
            disk=10,
            state='active',
        )
        self.load_topology(compute_topology)

        actions, ap = self._run_audit(
            {
                'compute_nodes': [
                    {'src_node': 'compute-other-1', 'dst_node': 'compute-dst'}
                ],
                'storage_pools': [
                    {
                        'src_pool': 'storage-src@backend1#pool1',
                        'dst_pool': 'storage-dst@backend2#pool1',
                    }
                ],
                'with_attached_volume': True,
                'parallel_total': 10,
                'parallel_per_pool': 4,
                'parallel_per_node': 4,
            }
        )

        vol_actions = [
            a for a in actions if a['action_type'] == 'volume_migrate'
        ]
        migrate_actions = [a for a in actions if a['action_type'] == 'migrate']

        self._assert_action(
            actions,
            'volume_migrate',
            resource_name='vol-attached',
            migration_type='migrate',
            destination_node='storage-dst@backend2#pool1',
        )
        self.assertEqual(3, len(vol_actions))

        # vm-other-1 on compute-other-1 IS in compute targets → migrated
        self.assertEqual(1, len(migrate_actions))
        self._assert_action(
            actions,
            'migrate',
            resource_name='vm-other-1',
            migration_type='live',
            destination_node='compute-dst',
        )

        self.assertEqual('RECOMMENDED', ap['state'])
        self._assert_efficacy_indicators(ap, planned_live=1, planned_volume=3)

    def test_storage_scope_volume_types(self):
        """A volume type in the audit scope selects the volumes of the type."""
        scope = [
            {'compute': []},
            {'storage': [{'volume_types': [{'name': 'type1'}]}]},
        ]
        # Both pools have a volume that could be retyped to type1.
        parameters = {
            'storage_pools': [
                {
                    'src_pool': 'storage-src@backend1#pool1',
                    'dst_type': 'type1',
                },
                {
                    'src_pool': 'storage-dst@backend2#pool1',
                    'dst_type': 'type1',
                },
            ]
        }

        actions, plan = self._run_scoped_audit(scope, parameters)

        # Only the type1 volumes are in the scope and they already have the
        # destination type, so vol-compatible-type and vol-dst, which have
        # other types, are not retyped.
        self.assertEqual(0, len(actions))
        self.assertEqual('SUCCEEDED', plan['state'])

    # Scope: storage availability_zones and exclude

    VOL_FREE_ID = 'cccc0002-0000-0000-0000-000000000002'
    VOL_DST_ID = 'cccc0003-0000-0000-0000-000000000003'
    OTHER_PROJECT_ID = 'bbbbbbbb-1111-2222-3333-444444444444'

    def _load_zoned_storage(self, drop_src_pool=False, volume_projects=None):
        """Load STORAGE_TOPOLOGY with one availability zone per node.

        storage-src@backend1 is in zone-src and storage-dst@backend2 in
        zone-dst. With drop_src_pool, the source pool is left out of the
        Cinder pool list while its volumes still report it as their host,
        so the collector keeps them in the model without a pool.
        volume_projects maps a volume id to the project id to load for
        that volume.
        """
        storage_topology = copy.deepcopy(STORAGE_TOPOLOGY)
        storage_topology.storage_nodes = [
            topology.StorageNode(host='storage-src@backend1', zone='zone-src'),
            topology.StorageNode(host='storage-dst@backend2', zone='zone-dst'),
        ]
        if drop_src_pool:
            storage_topology.pools = [
                pool
                for pool in storage_topology.pools
                if pool.name != 'storage-src@backend1#pool1'
            ]
        if volume_projects:
            for volume in storage_topology.volumes:
                if volume.id in volume_projects:
                    volume.project_id = volume_projects[volume.id]
        self.load_storage_topology(storage_topology)

    def _run_storage_scoped_retype(self, storage_scope):
        """Retype the volumes of the source pool to type2 within a scope."""
        return self._run_scoped_audit(
            [{'compute': []}, {'storage': storage_scope}],
            {
                'storage_pools': [
                    {
                        'src_pool': 'storage-src@backend1#pool1',
                        'dst_type': 'type2',
                    }
                ],
                'parallel_total': 6,
                'parallel_per_pool': 4,
                'parallel_per_node': 2,
            },
        )

    def _assert_retyped(self, actions, names):
        self.assertEqual(
            sorted(names),
            sorted(a['input_parameters']['resource_name'] for a in actions),
        )
        for name in names:
            self._assert_action(
                actions,
                'volume_migrate',
                resource_name=name,
                migration_type='retype',
                destination_type='type2',
            )

    def test_storage_scope_unmatched_zone(self):
        """A zone with no storage node leaves no volume to act on."""
        self._load_zoned_storage()

        actions, plan = self._run_storage_scoped_retype(
            [{'availability_zones': [{'name': 'zone-missing'}]}]
        )

        self.assertEqual(0, len(actions))
        self.assertEqual('SUCCEEDED', plan['state'])

    def test_storage_scope_matched_zone(self):
        """A zone keeps the volumes of its storage nodes."""
        self._load_zoned_storage()

        actions, plan = self._run_storage_scoped_retype(
            [{'availability_zones': [{'name': 'zone-src'}]}]
        )

        self.assertEqual('RECOMMENDED', plan['state'])
        self._assert_retyped(
            actions, ['vol-attached', 'vol-free', 'vol-compatible-type']
        )

    def test_storage_scope_zone_excluding_volume_outside(self):
        """Excluding a volume outside the matched zone does not fail."""
        self._load_zoned_storage()

        actions, plan = self._run_storage_scoped_retype(
            [
                {'availability_zones': [{'name': 'zone-src'}]},
                {'exclude': [{'volumes': [{'uuid': self.VOL_DST_ID}]}]},
            ]
        )

        self.assertEqual('RECOMMENDED', plan['state'])
        self._assert_retyped(
            actions, ['vol-attached', 'vol-free', 'vol-compatible-type']
        )

    def test_storage_scope_exclude_only(self):
        """A scope with only exclude rules keeps the other volumes."""
        self._load_zoned_storage()

        actions, plan = self._run_storage_scoped_retype(
            [{'exclude': [{'volumes': [{'uuid': self.VOL_FREE_ID}]}]}]
        )

        self.assertEqual('RECOMMENDED', plan['state'])
        self._assert_retyped(actions, ['vol-attached', 'vol-compatible-type'])

    def test_storage_scope_exclude_entry_applies_every_key(self):
        """One exclude entry applies the volume and the project.

        Bug 2192988: volumes and projects in the same exclude entry
        must both apply. vol-free is in another project, so the project
        rule does not remove it. The volume rule removes vol-free and
        the project rule removes the remaining volumes.
        """
        self._load_zoned_storage(
            volume_projects={self.VOL_FREE_ID: self.OTHER_PROJECT_ID}
        )

        actions, plan = self._run_storage_scoped_retype(
            [
                {
                    'exclude': [
                        {
                            'volumes': [{'uuid': self.VOL_FREE_ID}],
                            'projects': [
                                {'uuid': topology.DEFAULT_PROJECT_ID}
                            ],
                        }
                    ]
                }
            ]
        )

        self.assertEqual(0, len(actions))
        self.assertEqual('SUCCEEDED', plan['state'])

    def test_storage_scope_unmatched_zone_with_unmapped_volumes(self):
        """Volumes without a pool in the model are outside any zone."""
        self._load_zoned_storage(drop_src_pool=True)

        actions, plan = self._run_storage_scoped_retype(
            [{'availability_zones': [{'name': 'zone-missing'}]}]
        )

        self.assertEqual(0, len(actions))
        self.assertEqual('SUCCEEDED', plan['state'])

    def test_storage_scope_combined_zone_and_exclude(self):
        """A zone and an exclude in one entry match separate entries."""
        self._load_zoned_storage()
        combined = [
            {
                'availability_zones': [{'name': 'zone-src'}],
                'exclude': [{'volumes': [{'uuid': self.VOL_FREE_ID}]}],
            }
        ]
        separate = [
            {'availability_zones': [{'name': 'zone-src'}]},
            {'exclude': [{'volumes': [{'uuid': self.VOL_FREE_ID}]}]},
        ]

        combined_actions, combined_plan = self._run_storage_scoped_retype(
            combined
        )
        separate_actions, separate_plan = self._run_storage_scoped_retype(
            separate
        )

        kept = ['vol-attached', 'vol-compatible-type']
        self.assertEqual('RECOMMENDED', combined_plan['state'])
        self.assertEqual('RECOMMENDED', separate_plan['state'])
        self._assert_retyped(combined_actions, kept)
        self._assert_retyped(separate_actions, kept)

    def test_storage_scope_combined_zone_and_volume_type(self):
        """A zone and a volume type in one entry match separate entries."""
        self._load_zoned_storage()
        combined = [
            {
                'availability_zones': [{'name': 'zone-src'}],
                'volume_types': [{'name': 'type1'}],
            }
        ]
        separate = [
            {'availability_zones': [{'name': 'zone-src'}]},
            {'volume_types': [{'name': 'type1'}]},
        ]

        combined_actions, combined_plan = self._run_storage_scoped_retype(
            combined
        )
        separate_actions, separate_plan = self._run_storage_scoped_retype(
            separate
        )

        # vol-compatible-type is in zone-src but not of type1.
        kept = ['vol-attached', 'vol-free']
        self.assertEqual('RECOMMENDED', combined_plan['state'])
        self.assertEqual('RECOMMENDED', separate_plan['state'])
        self._assert_retyped(combined_actions, kept)
        self._assert_retyped(separate_actions, kept)

    def test_storage_scope_combined_other_zone_and_volume_type(self):
        """A volume type entry with another zone keeps no source volume."""
        self._load_zoned_storage()

        actions, plan = self._run_storage_scoped_retype(
            [
                {
                    'availability_zones': [{'name': 'zone-dst'}],
                    'volume_types': [{'name': 'type1'}],
                }
            ]
        )

        self.assertEqual(0, len(actions))
        self.assertEqual('SUCCEEDED', plan['state'])

    def test_storage_scope_combined_volume_type_and_exclude(self):
        """An exclude in the volume type entry drops a volume of the type."""
        self._load_zoned_storage()

        actions, plan = self._run_storage_scoped_retype(
            [
                {
                    'volume_types': [{'name': 'type1'}],
                    'exclude': [{'volumes': [{'uuid': self.VOL_FREE_ID}]}],
                }
            ]
        )

        self.assertEqual('RECOMMENDED', plan['state'])
        self._assert_retyped(actions, ['vol-attached'])

    def test_storage_scope_empty_volume_types(self):
        """An empty volume type list leaves no volume to act on."""
        self._load_zoned_storage()

        actions, plan = self._run_storage_scoped_retype([{'volume_types': []}])

        self.assertEqual(0, len(actions))
        self.assertEqual('SUCCEEDED', plan['state'])

    def test_storage_scope_volume_types_wildcard_in_other_entry(self):
        """A wildcard entry keeps the volumes of every type."""
        self._load_zoned_storage()

        actions, plan = self._run_storage_scoped_retype(
            [
                {'volume_types': [{'name': 'type1'}]},
                {'volume_types': [{'name': '*'}]},
            ]
        )

        self.assertEqual('RECOMMENDED', plan['state'])
        self._assert_retyped(
            actions, ['vol-attached', 'vol-free', 'vol-compatible-type']
        )

    def test_storage_scope_volume_type_without_backend(self):
        """A volume type without a backend selects its volumes."""
        self._load_zoned_storage()

        actions, plan = self._run_storage_scoped_retype(
            [{'volume_types': [{'name': 'cross-compatible'}]}]
        )

        self.assertEqual('RECOMMENDED', plan['state'])
        self._assert_retyped(actions, ['vol-compatible-type'])

    def test_storage_scope_volume_type_other_backend_name(self):
        """The backend section name does not need to match the type."""
        storage_topology = copy.deepcopy(STORAGE_TOPOLOGY)
        for pool in storage_topology.pools:
            if pool.name == 'storage-src@backend1#pool1':
                pool.volume_backend_name = 'LVM'
        for volume_type in storage_topology.volume_types:
            if volume_type.name == 'type1':
                volume_type.extra_specs = {'volume_backend_name': 'LVM'}
        self.load_storage_topology(storage_topology)

        actions, plan = self._run_storage_scoped_retype(
            [{'volume_types': [{'name': 'type1'}]}]
        )

        self.assertEqual('RECOMMENDED', plan['state'])
        self._assert_retyped(actions, ['vol-attached', 'vol-free'])

    # Scope: host_aggregates include

    def test_scope_aggregate_include(self):
        """Scope including 'all-hosts' aggregate sees both nodes.

        With both compute-src and compute-dst in scope, the strategy
        behaves the same as without scope: vm-active is live-migrated
        and vm-stopped is cold-migrated to compute-dst.
        """
        self.load_topology(SCOPED_COMPUTE_TOPOLOGY)

        scope = [{'compute': [{'host_aggregates': [{'name': 'all-hosts'}]}]}]

        actions, ap = self._run_scoped_audit(
            scope=scope,
            parameters={
                'compute_nodes': [
                    {'src_node': 'compute-src', 'dst_node': 'compute-dst'}
                ],
                'parallel_total': 6,
                'parallel_per_pool': 2,
                'parallel_per_node': 2,
            },
        )

        migrate_actions = [a for a in actions if a['action_type'] == 'migrate']
        self.assertEqual(2, len(migrate_actions))

        self._assert_action(
            actions,
            'migrate',
            resource_name='vm-active',
            migration_type='live',
            destination_node='compute-dst',
        )
        self._assert_action(
            actions,
            'migrate',
            resource_name='vm-stopped',
            migration_type='cold',
            destination_node='compute-dst',
        )

        self.assertEqual('RECOMMENDED', ap['state'])
        self._assert_efficacy_indicators(ap, planned_live=1, planned_cold=1)

    # Scope: exclude source compute node

    def test_scope_exclude_src_node(self):
        """Excluding compute-src removes it and its instances from model.

        When compute-src is excluded, its instances are removed from
        the scoped model. get_instances() finds no instances matching
        the src_node, so the audit produces an empty action plan.
        """
        self.load_topology(SCOPED_COMPUTE_TOPOLOGY)

        scope = [
            {
                'compute': [
                    {'host_aggregates': [{'name': '*'}]},
                    {
                        'exclude': [
                            {'compute_nodes': [{'name': 'compute-src'}]}
                        ]
                    },
                ]
            }
        ]

        actions, ap = self._run_scoped_audit(
            scope=scope,
            parameters={
                'compute_nodes': [
                    {'src_node': 'compute-src', 'dst_node': 'compute-dst'}
                ],
                'parallel_total': 6,
                'parallel_per_pool': 2,
                'parallel_per_node': 2,
            },
        )

        self.assertEqual(0, len(actions))
        self.assertEqual('SUCCEEDED', ap['state'])

    def test_scope_aggregate_and_exclude_src_node_in_one_entry(self):
        """An exclude next to a host aggregate in one entry is applied."""
        self.load_topology(SCOPED_COMPUTE_TOPOLOGY)

        scope = [
            {
                'compute': [
                    {
                        'host_aggregates': [{'name': 'all-hosts'}],
                        'exclude': [
                            {'compute_nodes': [{'name': 'compute-src'}]}
                        ],
                    }
                ]
            }
        ]

        actions, ap = self._run_scoped_audit(
            scope=scope,
            parameters={
                'compute_nodes': [
                    {'src_node': 'compute-src', 'dst_node': 'compute-dst'}
                ],
                'parallel_total': 6,
                'parallel_per_pool': 2,
                'parallel_per_node': 2,
            },
        )

        self.assertEqual(0, len(actions))
        self.assertEqual('SUCCEEDED', ap['state'])

    def test_scope_aggregate_zone_and_exclude_in_one_entry(self):
        """Every key of one entry is applied.

        The host aggregate matches no host and the availability zone
        matches both. The hosts of the zone are kept and the excluded
        instance is not migrated.
        """
        self.load_topology(SCOPED_COMPUTE_TOPOLOGY)

        active_uuid = SCOPED_COMPUTE_TOPOLOGY.instances[0].uuid
        scope = [
            {
                'compute': [
                    {
                        'host_aggregates': [{'name': 'missing'}],
                        'availability_zones': [{'name': 'nova'}],
                        'exclude': [{'instances': [{'uuid': active_uuid}]}],
                    }
                ]
            }
        ]

        actions, ap = self._run_scoped_audit(
            scope=scope,
            parameters={
                'compute_nodes': [
                    {'src_node': 'compute-src', 'dst_node': 'compute-dst'}
                ],
                'parallel_total': 6,
                'parallel_per_pool': 2,
                'parallel_per_node': 2,
            },
        )

        self.assertEqual(1, len(actions))
        self._assert_action(
            actions,
            'migrate',
            resource_name='vm-stopped',
            migration_type='cold',
            destination_node='compute-dst',
        )
        self.assertEqual('RECOMMENDED', ap['state'])

    # Scope: exclude destination compute node

    def test_scope_exclude_dst_node(self):
        """Excluding compute-dst does not prevent migrations.

        zone_migration passes dst_node as a name from the strategy
        parameters without verifying it exists in the scoped model.
        Instances on compute-src are still visible and migrate with
        destination_node='compute-dst'.
        """
        self.load_topology(SCOPED_COMPUTE_TOPOLOGY)

        scope = [
            {
                'compute': [
                    {'host_aggregates': [{'name': '*'}]},
                    {
                        'exclude': [
                            {'compute_nodes': [{'name': 'compute-dst'}]}
                        ]
                    },
                ]
            }
        ]

        actions, ap = self._run_scoped_audit(
            scope=scope,
            parameters={
                'compute_nodes': [
                    {'src_node': 'compute-src', 'dst_node': 'compute-dst'}
                ],
                'parallel_total': 6,
                'parallel_per_pool': 2,
                'parallel_per_node': 2,
            },
        )

        migrate_actions = [a for a in actions if a['action_type'] == 'migrate']
        self.assertEqual(2, len(migrate_actions))

        self._assert_action(
            actions,
            'migrate',
            resource_name='vm-active',
            migration_type='live',
            destination_node='compute-dst',
        )
        self._assert_action(
            actions,
            'migrate',
            resource_name='vm-stopped',
            migration_type='cold',
            destination_node='compute-dst',
        )

        self.assertEqual('RECOMMENDED', ap['state'])
        self._assert_efficacy_indicators(ap, planned_live=1, planned_cold=1)

    # Scope: exclude specific instance

    def test_scope_exclude_instance(self):
        """Excluded instance is not migrated.

        The scope marks vm-active with watcher_exclude=True, and
        zone_migration checks this flag before adding an instance to
        the migration plan, so only vm-stopped (not excluded) is
        migrated.
        """
        self.load_topology(SCOPED_COMPUTE_TOPOLOGY)

        excluded_uuid = 'bbbb0001-0000-0000-0000-000000000001'

        scope = [
            {
                'compute': [
                    {'host_aggregates': [{'name': '*'}]},
                    {'exclude': [{'instances': [{'uuid': excluded_uuid}]}]},
                ]
            }
        ]

        actions, ap = self._run_scoped_audit(
            scope=scope,
            parameters={
                'compute_nodes': [
                    {'src_node': 'compute-src', 'dst_node': 'compute-dst'}
                ],
                'parallel_total': 6,
                'parallel_per_pool': 2,
                'parallel_per_node': 2,
            },
        )

        # vm-stopped should always be migrated
        self._assert_action(
            actions,
            'migrate',
            resource_name='vm-stopped',
            migration_type='cold',
            destination_node='compute-dst',
        )

        migrate_actions = [a for a in actions if a['action_type'] == 'migrate']

        # vm-active is excluded from scope via watcher_exclude, so it
        # is not migrated; only vm-stopped is.
        self.assertEqual(1, len(migrate_actions))
        migrate_names = {
            a['input_parameters']['resource_name'] for a in migrate_actions
        }
        self.assertNotIn('vm-active', migrate_names)

        self.assertEqual('RECOMMENDED', ap['state'])
        self._assert_efficacy_indicators(ap, planned_cold=1)
