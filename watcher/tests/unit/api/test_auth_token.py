#    Licensed under the Apache License, Version 2.0 (the "License"); you may
#    not use this file except in compliance with the License. You may obtain
#    a copy of the License at
#
#         http://www.apache.org/licenses/LICENSE-2.0
#
#    Unless required by applicable law or agreed to in writing, software
#    distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
#    WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
#    License for the specific language governing permissions and limitations
#    under the License.

from unittest import mock

from watcher.api.middleware import auth_token
from watcher.tests.unit import base


class TestAuthTokenPublicRoutes(base.TestCase):
    def test_public_route_rejects_xml_suffix(self):
        with mock.patch.object(
            auth_token.auth_token.AuthProtocol, '__init__', return_value=None
        ):
            middleware = auth_token.AuthTokenMiddleware(
                mock.Mock(), {}, public_api_routes=['/v1']
            )

        patterns = middleware.public_api_routes
        self.assertTrue(any(pattern.match('/v1') for pattern in patterns))
        self.assertTrue(any(pattern.match('/v1.json') for pattern in patterns))
        self.assertFalse(any(pattern.match('/v1.xml') for pattern in patterns))
