"""Use systemd's inherited listeners, or an explicit loopback listener in tests."""
import os
import socket
import uvicorn


def main():
    config = uvicorn.Config('board.main:app', host='127.0.0.1', port=int(os.environ.get('OIB_PORT', '8788')),
                            access_log=False, proxy_headers=False, log_level='info', workers=1)
    descriptors = int(os.environ.get('LISTEN_FDS', '0')) if os.environ.get('LISTEN_PID') == str(os.getpid()) else 0
    sockets = [socket.socket(fileno=descriptor) for descriptor in range(3, 3 + descriptors)] or None
    uvicorn.Server(config).run(sockets=sockets)


if __name__ == '__main__':
    main()
