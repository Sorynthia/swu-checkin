"""Interactive SWU login, student information, and attendance menu."""
from getpass import getpass
from pathlib import Path
import sqlite3

from src import workflow
from src.captcha import recognize_captcha
from src.errors import OutcomeUnknown, XuegongError
from src.models import Site
from src.storage import Store

ROOT = Path(__file__).resolve().parent


def print_report(report, *, detailed=False):
    print('登录成功：已验证学工应用用户上下文。', flush=True)
    print('会话来源：' + ('已保存的有效会话' if report['session_reused'] else '本次认证'))
    user = report.get('user', {})
    for key, label in [('user_id', '学号'), ('user_name', '姓名'), ('role_id', '角色 ID')]:
        if user.get(key):
            print(f'{label}：{user[key]}')
    if 'attendance' in report:
        value = report['attendance']
        print('今日状态：' + ('已签到' if value['already_signed'] else '未签到'))
        print('签到时间窗口：' + ('开放' if value['in_time'] else '关闭'))
        if detailed:
            print(f"签到时段：{value.get('start_time') or '未返回'} 至 {value.get('end_time') or '未返回'}")
        site = value['sites'][0] if value['sites'] else None
        print('签到范围中心：' + ((site['name'] or '未命名中心') if site else '未返回'))
        if detailed:
            if site:
                print(f"  中心编号：{site['id']}")
                print(f"  中心经度：{site['longitude']}，中心纬度：{site['latitude']}（BD-09），签到半径：{site['radius_m']} 米")
            record = value.get('record', {})
            for key, label in [('DKRQ', '签到日期'), ('DKSJ', '签到时间'),
                               ('DDDM_DISPLAY', '签到地点'), ('QDDZ', '今日签到使用的地址')]:
                if record.get(key):
                    print(f'{label}：{record[key]}')
            saved = value.get('saved_addresses', [])
            if saved:
                print(f'已保存地址：{len(saved)} 个')
    result = report.get('checkin_result')
    if result:
        print('签到结果：' + {'signed': '签到成功，已回查确认',
                              'already_signed': '今天已经签到'}.get(result, result))


class RoleSelectionCancelled(Exception):
    """Return to the current menu before setting an application role."""


def choose_role(roles):
    print('当前账号有多个应用角色，请选择有“今日签到”权限的角色：')
    for index, (role_id, name) in enumerate(roles, 1):
        print(f'  {index}. {name or "未命名角色"}（角色 ID：{role_id}）')
    while True:
        value = input('选择角色编号（0 取消）：').strip()
        if value == '0':
            raise RoleSelectionCancelled
        try:
            index = int(value)
        except ValueError:
            print('角色编号必须是数字。')
            continue
        if 1 <= index <= len(roles):
            return roles[index - 1][0]
        print('角色编号超出范围。')


def choose_address(addresses, sites):
    if not addresses:
        return None
    print('可选签到地址：')
    for index, address in enumerate(addresses, 1):
        marker = '默认' if address.is_default else '自定义'
        print(f'  {index}. {address.name}（{marker}，范围中心编号：{address.site_id}）')
    value = input('选择地址编号（回车使用第一个）：').strip()
    if not value:
        return addresses[0]
    try:
        index = int(value)
    except ValueError:
        raise ValueError('地址编号必须是数字。') from None
    if not 1 <= index <= len(addresses):
        raise ValueError('地址编号超出范围。')
    return addresses[index - 1]


def show_addresses(addresses):
    if not addresses:
        print('当前没有保存地址。')
        return
    for index, address in enumerate(addresses, 1):
        marker = '默认' if address.is_default else '自定义'
        print(f'{index}. {address.name}（{marker}，范围中心编号：{address.site_id}）')
        print(f'   签到范围中心：{address.longitude}，{address.latitude}（BD-09），签到半径：{address.radius_m} 米')


def choose_address_index(addresses, prompt):
    show_addresses(addresses)
    if not addresses:
        return None
    value = input(prompt).strip()
    try:
        index = int(value)
    except ValueError:
        raise ValueError('地址编号必须是数字。') from None
    if not 1 <= index <= len(addresses):
        raise ValueError('地址编号超出范围。')
    return addresses[index - 1]


def manage_addresses(username):
    """Manage saved names locally; fetch server sites for additions and reset."""
    def fetch_report(*, restore=False):
        return workflow.run_workflow(
            root=ROOT, username=username,
            password_provider=lambda: getpass('密码：'),
            captcha_provider=recognize_captcha, mode='info', restore_addresses=restore,
            role_selector=choose_role)

    store = Store(ROOT)
    if not store.list_addresses(username):
        try:
            fetch_report()
        except RoleSelectionCancelled:
            print('已取消获取默认地址。')
        except (OSError, ValueError, RuntimeError, XuegongError, sqlite3.Error) as error:
            print('默认地址获取失败：' + str(error))
    while True:
        addresses = store.list_addresses(username)
        print('\n地址管理：1. 查看  2. 新增  3. 修改名称  4. 删除  5. 恢复默认  0. 返回')
        choice = input('请选择：').strip()
        if choice == '0':
            return
        try:
            if choice == '1':
                show_addresses(addresses)
            elif choice == '2':
                report = fetch_report()
                sites = report['attendance']['sites']
                if not sites:
                    print('服务器没有返回签到范围中心。')
                    continue
                site = sites[0]
                print(f"签到范围中心：{site['name'] or site['id']}")
                name = input(f"保存名称（回车使用“{site['name'] or site['id']}”）：").strip()
                store.add_address(username, Site(site['id'], site['name'] or site['id'],
                                                 site['longitude'], site['latitude'], site['radius_m']),
                                  name or site['name'] or site['id'])
                print('地址已保存。')
            elif choice == '3':
                selected = choose_address_index(addresses, '选择要修改的地址编号：')
                if selected:
                    name = input('新地址名称：').strip()
                    store.rename_address(username, selected.id, name)
                    print('地址名称已修改。')
            elif choice == '4':
                selected = choose_address_index(addresses, '选择要删除的地址编号：')
                if selected:
                    store.delete_address(username, selected.id)
                    print('地址已删除。')
            elif choice == '5':
                fetch_report(restore=True)
                print('已从服务器重新获取并恢复默认地址。')
            else:
                print('请输入菜单中的编号。')
        except RoleSelectionCancelled:
            print('已取消地址操作。')
        except (OSError, ValueError, RuntimeError, XuegongError, sqlite3.Error) as error:
            print('地址操作失败：' + str(error))


def main():
    username = ''
    print('SWU 学工\n查看信息、签到会自动登录并复用有效会话。')
    actions = {'1': 'login', '2': 'info', '3': 'checkin', '5': 'login'}
    try:
        while True:
            print(f"\n当前账号：{username or '未设置'}")
            print('1. 登录 / 验证会话\n2. 查看信息\n3. 签到\n4. 切换账号\n5. 重新登录\n6. 地址管理\n0. 退出')
            choice = input('请选择：').strip()
            if choice == '0':
                print('已退出。')
                return 0
            if choice == '4':
                username = input('新账号（回车取消）：').strip() or username
                continue
            if choice == '6':
                if not username:
                    username = input('账号：').strip()
                if username:
                    try:
                        manage_addresses(username)
                    except (OSError, sqlite3.Error) as error:
                        print('地址管理失败：' + str(error))
                else:
                    print('账号不能为空。')
                continue
            if choice not in actions:
                print('请输入菜单中的编号。')
                continue
            if not username:
                username = input('账号：').strip()
            if not username:
                print('账号不能为空。')
                continue
            try:
                report = workflow.run_workflow(
                    root=ROOT, username=username,
                    password_provider=lambda: getpass('密码：'),
                    captcha_provider=recognize_captcha,
                    mode=actions[choice], fresh=choice == '5',
                    role_selector=choose_role,
                    address_selector=choose_address,
                )
                print_report(report, detailed=choice == '2')
            except RoleSelectionCancelled:
                print('已取消本次操作。')
            except OutcomeUnknown as error:
                print('结果待核实：' + str(error))
                print('请先选择“查看信息”核实记录，勿直接重复提交。')
            except (OSError, ValueError, RuntimeError, XuegongError, sqlite3.Error) as error:
                print('操作失败：' + str(error))
    except (EOFError, KeyboardInterrupt):
        print('\n输入已取消。')
        return 130


if __name__ == '__main__':
    import sys
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    raise SystemExit(main())
