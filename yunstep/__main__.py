import argparse

from .httpd import server


def main():
    parser = argparse.ArgumentParser(description='运行蕴阶工作台')
    parser.add_argument('--host', choices=('127.0.0.1',), default='127.0.0.1', help='本机监听地址')
    parser.add_argument('--port', type=int, default=8360, help='本机监听端口')
    args = parser.parse_args()
    with server(args.host, args.port) as http:
        print(f'蕴阶工作台 http://{args.host}:{http.server_port}', flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
