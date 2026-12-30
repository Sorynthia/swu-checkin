"""Login, verified session reuse, and explicit attendance operations."""
from pathlib import Path

from gateway.solver import GatewaySolver
from .auth import AuthClient, parse_authenticated_user
from .checkin import CheckinClient
from .config import APP_ENTRY
from .errors import AuthenticationError, BusinessError
from .http import HttpClient
from .storage import Store


def run_workflow(*, root: Path, username: str, password_provider, captcha_provider,
                 mode='info', fresh=False, address_selector=None, role_selector=None,
                 restore_addresses=False, token_provider=None):
    if mode not in {'login', 'info', 'checkin'}:
        raise ValueError('Unknown operation')
    gateway = GatewaySolver()
    store = Store(root)
    report = {'operation': mode, 'authenticated': False, 'session_reused': False,
              'attendance_submitted': False}
    with HttpClient(gateway=gateway, token_provider=token_provider) as http:
        user = None
        if not fresh and store.load_session(username, http.session):
            try:
                user = parse_authenticated_user(http.request('GET', APP_ENTRY))
                report['session_reused'] = True
            except AuthenticationError:
                pass
        if user is None:
            user = AuthClient(http).login(username, password_provider(), captcha_provider)
        report['authenticated'] = True
        report['user'] = {'user_id': user.user_id, 'user_name': user.user_name,
                          'role_id': user.role_id}
        store.save_session(username, http.session)
        if mode != 'login':
            client = CheckinClient(http, expected_user_id=user.user_id)
            report['user']['role_id'] = client.initialize(role_selector=role_selector)
            attendance = client.get_info()
            if restore_addresses:
                store.restore_defaults(username, attendance.sites)
            else:
                store.sync_server_sites(username, attendance.sites)
            if mode == 'checkin':
                selected = None
                if not attendance.already_signed and attendance.in_time:
                    saved = store.list_addresses(username)
                    if address_selector:
                        if not saved:
                            raise BusinessError('没有保存地址，请先在地址管理中新增或恢复默认。')
                        selected = address_selector(saved, attendance.sites)
                result = client.check_in(address=selected, before=attendance)
                attendance = result.attendance
                report['checkin_result'] = result.status
                report['attendance_submitted'] = result.status == 'signed'
            report['attendance'] = {
                'already_signed': attendance.already_signed,
                'in_time': attendance.in_time,
                'start_time': attendance.config.get('DKKSSJ'),
                'end_time': attendance.config.get('DKJSSJ'),
                'record': {key: attendance.record[key]
                           for key in ('DKRQ', 'DKSJ', 'DDDM_DISPLAY', 'QDDZ')
                           if key in attendance.record},
                'sites': [{'id': s.id, 'name': s.name, 'longitude': s.longitude,
                           'latitude': s.latitude, 'radius_m': s.radius} for s in attendance.sites],
                'saved_addresses': [{'id': address.id, 'site_id': address.site_id,
                                     'name': address.name, 'is_default': address.is_default}
                                    for address in store.list_addresses(username)],
            }
            store.save_session(username, http.session)
    return report
