# Copyright (c) 2026 Red Hat, Inc.
#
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

import warnings

from unittest import mock

from watcher.decision_engine.goal import goals
from watcher.tests.unit import base


class TestGoalDeprecation(base.TestCase):
    def test_deprecated_goals_emit_warning(self):
        for goal_cls in (
            goals.ThermalOptimization,
            goals.AirflowOptimization,
            goals.NoisyNeighborOptimization,
            goals.SavingEnergy,
        ):
            with self.subTest(goal=goal_cls.__name__):
                with self.assertWarns(DeprecationWarning):
                    goal_cls(config=mock.Mock())

    def test_supported_goals_do_not_warn(self):
        for goal_cls in (
            goals.ServerConsolidation,
            goals.WorkloadBalancing,
            goals.HardwareMaintenance,
            goals.ClusterMaintaining,
        ):
            with self.subTest(goal=goal_cls.__name__):
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter("always")
                    goal_cls(config=mock.Mock())
                deprecations = [
                    warning
                    for warning in caught
                    if issubclass(warning.category, DeprecationWarning)
                ]
                self.assertEqual([], deprecations)
