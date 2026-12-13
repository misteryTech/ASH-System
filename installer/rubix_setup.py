"""Configures the installed Rubix System. The installer runs it, hidden:

    python.exe -I rubix_setup.py install   --data DIR --config FILE --result FILE
    python.exe -I rubix_setup.py upgrade   --data DIR --result FILE
    python.exe -I rubix_setup.py uninstall --data DIR

install   first install: checks the database login, creates the database,
          writes <data>\\.env, creates the tables and the first Administrator,
          then registers and starts the background server.
upgrade   the system is already set up: updates the tables and static files
          and restarts the server, keeping all settings and data.
uninstall stops the server and removes the scheduled task and firewall rule.
          The database and the data folder are kept.

The result file gets "OK" or "ERROR" on its first line and a message after.
"""

import argparse
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
PYTHONW = APP_DIR / "python" / "pythonw.exe"
TASK_NAME = "Rubix System Server"
FIREWALL_RULE = "Rubix System"
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW


class SetupError(Exception):
    pass


def run(args):
    return subprocess.run(args, capture_output=True, text=True, creationflags=NO_WINDOW)


# ---------- settings file ----------

def read_config(path):
    """key=value lines (UTF-8) written by the installer."""
    values = {}
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value
    return values


def quote(value):
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def write_env(data_dir, cfg):
    env_path = data_dir / ".env"
    old = {}
    if env_path.exists():
        from dotenv import dotenv_values

        old = dotenv_values(env_path)
    lines = {
        "SECRET_KEY": old.get("SECRET_KEY") or secrets.token_urlsafe(50),
        "DEBUG": "False",
        "ALLOWED_HOSTS": "*",
        "USE_HTTPS": "False",
        "SERVE_FILES": "True",
        "SERVER_PORT": cfg["server_port"],
        "DB_NAME": cfg["db_name"],
        "DB_USER": cfg["db_user"],
        "DB_PASSWORD": cfg["db_password"],
        "DB_HOST": cfg["db_host"],
        "DB_PORT": cfg["db_port"],
        "STAFF_DEVICE_IPS": cfg.get("staff_ips", "").strip(),
    }
    text = "# Rubix System settings. Re-run the installer to change the database login.\n"
    text += "".join(f"{k}={quote(v)}\n" for k, v in lines.items())
    data_dir.mkdir(parents=True, exist_ok=True)
    env_path.write_text(text, encoding="utf-8")


# ---------- checks ----------

def check_database(cfg):
    if not re.fullmatch(r"[A-Za-z0-9_]{1,64}", cfg["db_name"]):
        raise SetupError("The database name may use only letters, numbers and _ (underscore).")
    import MySQLdb

    try:
        conn = MySQLdb.connect(
            host=cfg["db_host"], port=int(cfg["db_port"]), user=cfg["db_user"],
            passwd=cfg["db_password"], charset="utf8mb4", connect_timeout=8,
        )
    except ValueError:
        raise SetupError("The database port must be a number, like 3306.")
    except MySQLdb.Error as exc:
        code = exc.args[0] if exc.args else 0
        if code == 1045:
            raise SetupError("The database user name or password is wrong.")
        if code in (2002, 2003, 2005):
            raise SetupError(
                f"Can't reach MySQL/MariaDB at {cfg['db_host']}:{cfg['db_port']}. "
                "Check that the database server is installed and running, and the port is right."
            )
        raise SetupError(f"Database error: {exc}")
    try:
        cur = conn.cursor()
        cur.execute(
            f"CREATE DATABASE IF NOT EXISTS `{cfg['db_name']}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        )
    except MySQLdb.Error as exc:
        raise SetupError(f"Couldn't create the database '{cfg['db_name']}': {exc}")
    finally:
        conn.close()


def check_port(port, data_dir):
    try:
        port = int(port)
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise SetupError("The web port must be a number from 1 to 65535, like 8080.")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("0.0.0.0", port))
        except OSError:
            raise SetupError(f"Port {port} is already used by another program on this computer. Choose another web port.")


# ---------- Django ----------

def django_setup(data_dir):
    os.environ["RUBIX_DATA_DIR"] = str(data_dir)
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
    sys.path.insert(0, str(APP_DIR))
    import django

    django.setup()


def update_database():
    from django.core.management import call_command

    call_command("migrate", interactive=False, verbosity=0)
    call_command("collectstatic", interactive=False, verbosity=0)


def create_admin(cfg):
    """The first Administrator, unless the database already has one."""
    from django.contrib.auth import get_user_model

    User = get_user_model()
    if User.objects.filter(role=User.Roles.ADMIN).exists():
        return "This database already has an Administrator, so no new one was created. Log in with that account."
    username = cfg["admin_username"].strip()
    email = cfg["admin_email"].strip()
    password = cfg["admin_password"]
    if User.objects.filter(username=username).exists() or User.objects.filter(email=email).exists():
        raise SetupError("A user with that Administrator user name or email already exists in this database.")
    User.objects.create_user(
        username=username, email=email, password=password, role=User.Roles.ADMIN,
        is_staff=True, is_superuser=True,
    )
    return f"Administrator account '{username}' created."


def set_store_name(cfg):
    name = cfg.get("store_name", "").strip()
    if not name:
        return
    from apps.store.models import StoreSettings

    obj = StoreSettings.load()
    obj.merchant_name = name[:100]
    obj.save()


# ---------- background server and firewall ----------

TASK_XML = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Runs the Rubix System web server in the background.</Description></RegistrationInfo>
  <Triggers>
    <BootTrigger><Enabled>true</Enabled></BootTrigger>
    <TimeTrigger>
      <Repetition><Interval>PT5M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>
      <StartBoundary>2024-01-01T00:00:00</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>
  </Triggers>
  <Principals><Principal id="Author"><UserId>S-1-5-18</UserId><RunLevel>HighestAvailable</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings><StopOnIdleEnd>false</StopOnIdleEnd><RestartOnIdle>false</RestartOnIdle></IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>5</Priority>
    <RestartOnFailure><Interval>PT1M</Interval><Count>999</Count></RestartOnFailure>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>"{pythonw}"</Command>
      <Arguments>-I "{script}"</Arguments>
      <WorkingDirectory>{app}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def xml_escape(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def stop_server():
    run(["schtasks", "/End", "/TN", TASK_NAME])
    time.sleep(2)


def install_server(port):
    xml = TASK_XML.format(
        pythonw=xml_escape(PYTHONW), script=xml_escape(APP_DIR / "rubix_server.py"), app=xml_escape(APP_DIR)
    )
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "task.xml"
        path.write_text(xml, encoding="utf-16")
        result = run(["schtasks", "/Create", "/TN", TASK_NAME, "/XML", str(path), "/F"])
    if result.returncode != 0:
        raise SetupError(f"Couldn't create the background task: {result.stderr.strip() or result.stdout.strip()}")
    run(["netsh", "advfirewall", "firewall", "delete", "rule", f"name={FIREWALL_RULE}"])
    run([
        "netsh", "advfirewall", "firewall", "add", "rule", f"name={FIREWALL_RULE}", "dir=in", "action=allow",
        "protocol=TCP", f"localport={port}", "profile=private,domain",
    ])
    run(["schtasks", "/Run", "/TN", TASK_NAME])


def wait_until_up(port, seconds=45):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/accounts/login/", timeout=5) as resp:
                if resp.status < 500:
                    return True
        except urllib.error.HTTPError as exc:
            if exc.code < 500:
                return True
        except OSError:
            pass
        time.sleep(1)
    return False


def remove_server():
    stop_server()
    run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"])
    run(["netsh", "advfirewall", "firewall", "delete", "rule", f"name={FIREWALL_RULE}"])


# ---------- commands ----------

def do_install(data_dir, cfg):
    stop_server()
    check_port(cfg["server_port"], data_dir)
    check_database(cfg)
    write_env(data_dir, cfg)
    django_setup(data_dir)
    update_database()
    message = create_admin(cfg)
    set_store_name(cfg)
    return finish(cfg["server_port"], message)


def do_upgrade(data_dir):
    from dotenv import dotenv_values

    env = dotenv_values(data_dir / ".env")
    stop_server()
    django_setup(data_dir)
    try:
        update_database()
    except Exception as exc:
        raise SetupError(f"Couldn't update the database: {exc}")
    return finish(env.get("SERVER_PORT") or "8080", "Your settings and data were kept.")


def finish(port, message):
    install_server(port)
    if not wait_until_up(port):
        raise SetupError(
            f"The system was installed but the server didn't answer on port {port}. "
            f"See the log files in the data folder's logs folder. {message}"
        )
    return message


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["install", "upgrade", "uninstall"])
    parser.add_argument("--data", required=True)
    parser.add_argument("--config")
    parser.add_argument("--result")
    args = parser.parse_args()
    data_dir = Path(args.data)
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "logs").mkdir(exist_ok=True)

    status, message = "OK", ""
    try:
        if args.command == "install":
            cfg = read_config(args.config)
            try:
                os.remove(args.config)  # it holds passwords
            except OSError:
                pass
            message = do_install(data_dir, cfg)
        elif args.command == "upgrade":
            message = do_upgrade(data_dir)
        else:
            remove_server()
    except SetupError as exc:
        status, message = "ERROR", str(exc)
    except Exception as exc:  # anything unexpected: keep the details in the log
        import traceback

        (data_dir / "logs" / "setup-error.log").write_text(traceback.format_exc(), encoding="utf-8")
        status, message = "ERROR", f"Setup failed: {exc}. Details: {data_dir / 'logs' / 'setup-error.log'}"
    if args.result:
        Path(args.result).write_text(f"{status}\n{message}\n", encoding="utf-8-sig")
    sys.exit(0 if status == "OK" else 1)


if __name__ == "__main__":
    main()
