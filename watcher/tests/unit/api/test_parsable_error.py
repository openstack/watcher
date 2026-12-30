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

from oslo_serialization import jsonutils
from webob import Request

from watcher.api.middleware import parsable_error
from watcher.tests.unit import base


def _error_app(environ, start_response):
    start_response(
        '400 Bad Request',
        [('Content-Type', 'text/plain'), ('Content-Length', '4')],
    )
    return [b'boom']


def _json_fault_app(environ, start_response):
    body = b'{"faultstring": "bad request", "faultcode": "Client"}'
    start_response(
        '400 Bad Request',
        [
            ('Content-Type', 'application/json'),
            ('Content-Length', str(len(body))),
        ],
    )
    return [body]


def _ok_app(environ, start_response):
    start_response(
        '200 OK',
        [('Content-Type', 'application/json'), ('Content-Length', '2')],
    )
    return [b'{}']


class TestParsableErrorMiddleware(base.TestCase):
    def _get(self, app, accept):
        request = Request.blank('/v1', headers={'Accept': accept})
        return request.get_response(app)

    def test_xml_accept_returns_json_error(self):
        app = parsable_error.ParsableErrorMiddleware(_error_app)
        response = self._get(app, 'application/xml')

        self.assertEqual(400, response.status_int)
        self.assertEqual('application/json', response.content_type)
        self.assertEqual(
            {'error_message': 'boom'}, jsonutils.loads(response.body)
        )
        self.assertNotIn(b'<error_message>', response.body)

    def test_json_accept_returns_json_error(self):
        app = parsable_error.ParsableErrorMiddleware(_error_app)
        response = self._get(app, 'application/json')

        self.assertEqual('application/json', response.content_type)
        self.assertEqual(
            {'error_message': 'boom'}, jsonutils.loads(response.body)
        )

    def test_json_fault_body_is_not_double_encoded(self):
        app = parsable_error.ParsableErrorMiddleware(_json_fault_app)
        response = self._get(app, 'application/xml')

        self.assertEqual('application/json', response.content_type)
        self.assertEqual(
            {
                'error_message': {
                    'faultstring': 'bad request',
                    'faultcode': 'Client',
                }
            },
            jsonutils.loads(response.body),
        )

    def test_success_response_is_unchanged(self):
        app = parsable_error.ParsableErrorMiddleware(_ok_app)
        response = self._get(app, 'application/xml')

        self.assertEqual(200, response.status_int)
        self.assertEqual('application/json', response.content_type)
        self.assertEqual(b'{}', response.body)
