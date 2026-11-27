import os
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from core.http_app import app, ensure_bootstrapped, logger


class ThreadedWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class QuietWSGIRequestHandler(WSGIRequestHandler):
    def log_message(self, format, *args):
        logger.info("%s - %s", self.address_string(), format % args)


def create_server(host='', port=8081):
    ensure_bootstrapped()
    return make_server(host, port, app, server_class=ThreadedWSGIServer, handler_class=QuietWSGIRequestHandler)


def run(port=None):
    if port is None:
        port = int(os.environ.get('PORT', 8081))
    httpd = create_server('', port)
    logger.info("SkyBound Server running at http://localhost:%d/", port)
    httpd.serve_forever()


if __name__ == '__main__':
    run()
