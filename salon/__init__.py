import os
import secrets

import click
from flask import Flask, send_from_directory
from werkzeug.security import generate_password_hash

from . import db as dbmod


def create_app(test_config=None) -> Flask:
    app = Flask(__name__, static_folder="static", static_url_path="/static")
    app.config.update(
        DB_PATH=os.environ.get("SALON_DB_PATH", os.path.join(os.getcwd(), "data", "salon.db")),
        SECRET_KEY=os.environ.get("SALON_SECRET_KEY") or secrets.token_hex(32),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 30,   # 登录保持 30 天
        JSON_AS_ASCII=False,
    )
    if test_config:
        app.config.update(test_config)
    if not os.environ.get("SALON_SECRET_KEY") and not app.config.get("TESTING"):
        app.logger.warning("没有设置 SALON_SECRET_KEY：每次重启都需要重新登录。")

    app.teardown_appcontext(dbmod.close_db)

    # 启动时自动建表（已存在则跳过）
    with app.app_context():
        dbmod.init_schema(dbmod.get_db())

    from .api import bp
    app.register_blueprint(bp)

    @app.get("/")
    def index():
        return send_from_directory(app.static_folder, "index.html")

    @app.cli.command("init-db")
    def init_db_cmd():
        """建表。"""
        dbmod.init_schema(dbmod.get_db())
        click.echo(f"数据库已就绪：{app.config['DB_PATH']}")

    @app.cli.command("create-user")
    @click.argument("username")
    @click.password_option(prompt="密码")
    def create_user_cmd(username, password):
        """新建登录账号，或修改已有账号的密码。"""
        db = dbmod.get_db()
        h = generate_password_hash(password)
        if db.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone():
            db.execute("UPDATE users SET password_hash=? WHERE username=?", (h, username))
            click.echo(f"已修改 {username} 的密码")
        else:
            db.execute("INSERT INTO users (username, password_hash, created_at) VALUES (?,?,?)",
                       (username, h, dbmod.now_str()))
            click.echo(f"已创建账号 {username}")
        db.commit()

    @app.cli.command("seed-demo")
    def seed_demo_cmd():
        """放一些演示数据（只在空数据库上用）。"""
        from .demo import seed
        seed(dbmod.get_db())
        click.echo("演示数据已写入")

    return app
