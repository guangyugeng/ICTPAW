"""Offline binding for stopped QwenPaw Hub runtimes. No Hub database writes."""
import argparse
import fcntl
import hashlib
import importlib.metadata
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import tempfile
from urllib.parse import urlsplit

from assets import DEFAULT, MODELS, need, digest


def atomic(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        stage = Path(tmp) / 'new'
        stage.write_bytes(content)
        stage.chmod(0o600)
        stage.replace(path)


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode()


def read_registry(hub, rid=None):
    with sqlite3.connect((hub / 'control.db').as_uri() + '?mode=ro', uri=True) as db:
        db.row_factory = sqlite3.Row
        return [dict(r) for r in db.execute(
            'SELECT runtime_id,tenant_id,owner_user_id,observed_state,desired_state,provisioner '
            'FROM runtimes WHERE deleted_at IS NULL AND (? IS NULL OR runtime_id=?)', (rid, rid))]


def check_addr(url, provisioner):
    x = urlsplit(url)
    need(x.scheme in ('http','https') and not (x.username or x.password or x.query or x.fragment)
         and not x.path and x.port and x.hostname, '填写内网服务根地址和端口，末尾不要带 /v1')
    addr = ipaddress.ip_address(x.hostname)
    need(addr.is_private and not addr.is_unspecified and not addr.is_link_local, '仅可连接内网 IP')
    need(x.scheme == 'https' or addr.is_loopback, '非回环地址必须使用 HTTPS')
    need(provisioner != 'docker' or not addr.is_loopback, '容器内的回环地址无法连接宿主机')


def settings(before, model, slow_cpu=False):
    original = json.loads(before)
    need(not original.get('decision_model'), '该智能体已有决策模型，请先核对冲突')
    original['decision_model'] = {'provider_id':'typesafe', 'model':model}
    running = original.setdefault('running', {})
    need(running.get('context_manager_backend', 'light') == 'light', '该智能体未使用 light 上下文')
    light = running.setdefault('light_context_config', {})
    light.setdefault('context_compact_config', {})['enabled'] = True
    opts = light.setdefault('decision_compact_config', {})
    opts.update(enabled=True, max_concurrency=1,
                max_state_tokens=min(1200, opts.get('max_state_tokens', 1200)),
                max_request_tokens=min(2048, opts.get('max_request_tokens', 2048)),
                evidence_chars=min(1200, opts.get('evidence_chars', 1200)))
    if slow_cpu:
        opts['total_timeout_seconds'] = 120
    return encoded(original)


def restore(before, installed, current):
    """Only revert leaves managed by the binder. Refuse conflicting user edits."""
    missing = object()
    def merge(old, target, live):
        if old == target:
            return live
        if live == target:
            return old
        if isinstance(target, dict) and isinstance(live, dict) and (old is missing or isinstance(old, dict)):
            previous = {} if old is missing else old
            updated = dict(live)
            for key in target.keys() | previous.keys():
                value = merge(previous.get(key, missing),target.get(key, missing),live.get(key, missing))
                if value is missing:
                    updated.pop(key, None)
                else:
                    updated[key] = value
            return updated
        raise ValueError('已撤销访问。受管字段已被另行修改，请手动核对还原')
    if current == installed:
        return before
    return encoded(merge(json.loads(before), json.loads(installed), json.loads(current)))


def verify_managed(secret_dir, provider, receipt, handle, model):
    with tempfile.TemporaryDirectory() as working:
        os.environ.update(QWENPAW_DISABLE_KEYRING='1', QWENPAW_WORKING_DIR=working,
                          QWENPAW_SECRET_DIR=str(secret_dir))
        from qwenpaw.security.secret_store import decrypt_dict_fields, PROVIDER_SECRET_FIELDS
        config = decrypt_dict_fields(json.loads(provider.read_bytes()), PROVIDER_SECRET_FIELDS)
        key = config.get('api_key', '')
        need(key.startswith('pc_' + handle + '.') and
             hashlib.sha256(key.encode()).hexdigest() == receipt.get('fingerprint') and
             config.get('base_url') == receipt.get('url') and
             {m['id'] for m in config.get('extra_models', [])} <= {model} and
             not config.get('custom_headers'), '该供应商被另行修改，未自动覆盖')


def setup_provider(secret_dir, path, model, url, key):
    need(importlib.metadata.version('qwenpaw') == '2.3.1.post1', '仅适配 QwenPaw 2.3.1.post1')
    # Use a fresh process and a clean work directory for each member.
    with tempfile.TemporaryDirectory() as working:
        os.environ.update(QWENPAW_DISABLE_KEYRING='1', QWENPAW_WORKING_DIR=working,
                          QWENPAW_SECRET_DIR=str(secret_dir))
        from qwenpaw.constant import SECRET_DIR
        from qwenpaw.providers.provider_catalog import PROVIDER_TYPESAFE
        from qwenpaw.providers.provider_persistence import write_provider_snapshot
        need(SECRET_DIR.resolve() == secret_dir, '凭据目录与指定 Runtime 不一致')
        provider = PROVIDER_TYPESAFE.configuration_snapshot()
        provider.update_config({'enabled': True, 'api_key':key, 'base_url':url,
                                'extra_models':[{'id':model, 'name':model, 'model_type':'decision'}]})
        need(provider.base_url == url, '供应商地址未生效')
        provider.validate_model_selection(model, 'decision')
        write_provider_snapshot(provider, path)
        need(key.encode() not in path.read_bytes(), '供应商凭据未加密')


def apply(a, hub, state):
    rid = a.runtime
    need(re.fullmatch(r'[a-zA-Z0-9_-]{1,120}', rid) and re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', a.agent),
         'Runtime 或智能体 ID 不合法')
    handle = hashlib.sha256(rid.encode()).hexdigest()[:32]
    grant = state / 'clients' / handle
    entry = state / 'bindings' / handle
    if a.action == 'revoke':
        grant.unlink(missing_ok=True)
        print('已撤销该 Runtime 后续请求的权限。')
        return
    records = read_registry(hub, rid)
    need(len(records) == 1, 'Hub 未找到唯一有效的 Runtime')
    r = records[0]
    need(r['observed_state'] in ('stopped','created') and r['desired_state'] in ('stopped','created'),
         '请先在 Hub 停止目标 Runtime，避免覆盖运行时配置')
    root = hub / 'runtimes' / rid
    work = root / 'working'
    secret = root / 'secrets'
    agent = work / 'workspaces' / a.agent / 'agent.json'
    provider = secret / 'providers' / 'builtin' / 'typesafe.json'
    for path in [agent, provider, secret / '.master_key']:
        need(path.resolve() == path, '拒绝跟随 Runtime 配置路径中的软链接')
    need(secret.is_dir() and agent.is_file(), '请确认目标已初始化，且存在该智能体')
    ident = [str(hub), rid, r['tenant_id'], r['owner_user_id'], a.agent]
    if a.action in ("preview", "extend", "detach"):
        from deploy_extension import handle_action
        return handle_action(a, hub, records, work, entry, agent, provider, grant, ident, handle)
    if a.action == 'undo':
        need(not (entry / "extension.json").exists(), "请先执行 detach 移除插件。紧急停权请用 revoke")
        receipt = json.loads((entry / 'receipt.json').read_bytes())
        need(ident == receipt['identity'], '绑定对象已变化')
        grant.unlink(missing_ok=True)
        before = (entry / 'agent.original').read_bytes()
        need(hashlib.sha256(before).hexdigest() == receipt['before'], '备份校验失败')
        installed = (entry / 'agent.installed').read_bytes()
        need(hashlib.sha256(installed).hexdigest() == receipt['agent'], '绑定快照校验失败')
        live = agent.read_bytes()
        restored = restore(before, installed, live)
        provider_hash = digest(provider)
        if provider_hash != receipt['provider']:
            verify_managed(secret, provider, receipt, handle, json.loads(installed)['decision_model']['model'])
        need(read_registry(hub,rid) == records and agent.read_bytes() == live and digest(provider)==provider_hash,
             '目标已变化，未覆盖配置')
        atomic(entry / 'provider.retired', provider.read_bytes())
        atomic(agent, restored)
        provider.unlink()
        entry.rename(entry.with_name(handle + '.retired-' + secrets.token_hex(5)))
        print('已撤销访问并恢复目标智能体配置。')
        return
    check_addr(a.url, r['provisioner'])
    need(not entry.exists() and not grant.exists(), '该 Runtime 已有绑定，未重复发放')
    need(not provider.exists(), '该 Runtime 已有 TypeSafe 配置，未覆盖')
    need(not (secret / 'providers.json').exists(), '请先完成旧版配置迁移')
    before = agent.read_bytes()
    need(json.loads(before).get('id') == a.agent, '智能体文件与 ID 不一致')
    after = settings(before, a.model, a.slow_cpu)
    if a.action == 'plan':
        print('检查通过。仅为指定智能体绑定', a.model, '并启用自动上下文压缩和决策压缩。')
        return
    token = 'pc_' + handle + '.' + secrets.token_urlsafe(32)
    provider.parent.mkdir(parents=True, exist_ok=True)
    grant.parent.mkdir(parents=True, exist_ok=True)
    entry.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=state) as tmp:
        stage = Path(tmp)
        snapshot = stage / 'typesafe.json'
        setup_provider(secret, snapshot, a.model, a.url, token)
        receipt = dict(identity=ident, url=a.url, fingerprint=hashlib.sha256(token.encode()).hexdigest(),
                       agent=hashlib.sha256(after).hexdigest(),
                       before=hashlib.sha256(before).hexdigest(), provider=digest(snapshot))
        need(read_registry(hub,rid) == records and agent.read_bytes() == before and not provider.exists(),
             '检查期间目标发生变化，已停止')
        entry.mkdir()
        try:
            atomic(entry / 'agent.original', before)
            atomic(entry / 'agent.installed', after)
            atomic(entry / 'receipt.json', encoded(receipt))
            atomic(provider, snapshot.read_bytes())
            atomic(agent, after)
            atomic(grant, hashlib.sha256(token.encode()).hexdigest().encode())
        except BaseException:
            grant.unlink(missing_ok=True)
            if agent.read_bytes() == after:
                atomic(agent, before)
            if provider.exists() and digest(provider) == receipt['provider']:
                provider.unlink()
            entry.rename(entry.with_name(handle + '.incomplete-' + secrets.token_hex(4)))
            raise
    print('绑定完成。启动目标 Runtime 后再复验，聊天模型和审批策略保持原样。')


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['list', 'plan', 'bind', 'revoke', 'undo', 'preview', 'extend', 'detach'])
    p.add_argument('--hub', type=Path, required=True, help='含 control.db 的 Hub 根目录')
    p.add_argument('--runtime')
    p.add_argument('--agent', default='default')
    p.add_argument('--state', type=Path)
    p.add_argument('--slow-cpu', action='store_true', help='将上限设为 120 秒，和慢速 CPU 网关配套')
    p.add_argument('--model', choices=MODELS, default=DEFAULT)
    p.add_argument('--url', default='http://127.0.0.1:19081')
    p.add_argument('--tool-review', action='store_true', help='仅对 AUTO 或已为 JEV 的智能体使用原生决策审批')
    p.add_argument('--observe', action='store_true', help='只观察插件的决策，不改变流程')
    p.add_argument('--budget', type=float, help='插件单次回复总等待预算，单位秒')
    p.add_argument('--max-calls', type=int, default=3)
    p.add_argument('--confidence', type=float, default=.85)
    p.add_argument('--sop-catalog', type=Path)
    a = p.parse_args()
    if a.action not in ('extend','preview') and (a.tool_review or a.observe or a.sop_catalog):
        p.error("插件选项只适用于 preview 和 extend")
    if a.budget is None:
        a.budget = 120 if a.slow_cpu else 12
    hub = a.hub.resolve()
    if a.action == 'list':
        for r in read_registry(hub):
            print(r['runtime_id'], r['provisioner'], r['observed_state'])
        return
    need(a.runtime and a.state, '请指定 --runtime 和 --state')
    state = a.state.resolve()
    need(not state.is_relative_to(hub / 'runtimes'), '管理目录不可放在个人 Runtime 中')
    state.mkdir(parents=True, exist_ok=True)
    need(not state.stat().st_mode & 0o077, '管理目录权限应为 0700')
    with (state / 'bindings.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        apply(a, hub, state)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, sqlite3.Error) as exc:
        raise SystemExit(str(exc)) from None
