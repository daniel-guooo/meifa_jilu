"""本地试用：python run.py，然后浏览器打开 http://127.0.0.1:8000"""
import os

from waitress import serve

from salon import create_app

if __name__ == "__main__":
    app = create_app()
    port = int(os.environ.get("PORT", "8000"))
    print(f"美发业绩系统已启动：http://127.0.0.1:{port}  （按 Ctrl+C 停止）")
    serve(app, host=os.environ.get("HOST", "127.0.0.1"), port=port)
