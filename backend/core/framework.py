import datetime
import html
import os
import re

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATES_DIR = os.path.join(BASE_DIR, "core", "templates")

TOKEN_RE = re.compile(r'({%.*?%}|{{.*?}}|{#.*?#})', re.DOTALL)


def _resolve_path(expr, context):
    """Resolve a dotted variable path, string literal, or integer literal from context."""
    expr = expr.strip()
    if not expr:
        return None
    if (expr.startswith('"') and expr.endswith('"')) or (expr.startswith("'") and expr.endswith("'")):
        return expr[1:-1]
    if re.fullmatch(r'-?\d+', expr):
        return int(expr)
    if expr == 'True':
        return True
    if expr == 'False':
        return False
    if expr == 'None':
        return None

    parts = expr.split('.')
    val = context.get(parts[0], None)
    for part in parts[1:]:
        if val is None:
            return None
        if isinstance(val, dict):
            val = val.get(part, None)
        elif hasattr(val, part):
            val = getattr(val, part)
            if callable(val) and not isinstance(val, type):
                try:
                    val = val()
                except TypeError:
                    return None
        else:
            return None
    return val


def _apply_filters(val, filters):
    """Apply pipe-separated template filters safely."""
    for filt in filters:
        filt = filt.strip()
        if ':' in filt:
            fname, arg = filt.split(':', 1)
            fname = fname.strip()
            arg = arg.strip()
            if (arg.startswith('"') and arg.endswith('"')) or (arg.startswith("'") and arg.endswith("'")):
                arg = arg[1:-1]
        else:
            fname, arg = filt, None

        if fname == 'default':
            if val is None or val == '' or val == [] or val == {}:
                val = arg if arg is not None else ''
        elif fname == 'length':
            val = len(val) if isinstance(val, (list, tuple, dict, str, set)) else 0
        elif fname == 'date':
            val = _format_date(val, arg)
        elif fname == 'timesince':
            val = _format_timesince(val)
    return '' if val is None else str(val)


def _format_date(val, fmt=None):
    if not val:
        return ''
    s = str(val).strip()
    dt = None
    for pattern in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M', '%Y-%m-%d'):
        try:
            dt = datetime.datetime.strptime(s[:19], pattern)
            break
        except ValueError:
            continue
    if dt is None:
        return s.split()[0] if ' ' in s else s
    if not fmt:
        return dt.strftime('%b %d, %Y')
    py_fmt = fmt.replace('Y', '%Y').replace('m', '%m').replace('d', '%d').replace('H', '%H').replace('i', '%M').replace('M', '%b')
    return dt.strftime(py_fmt)


def _format_timesince(val):
    if not val:
        return 'just now'
    s = str(val).strip()
    dt = None
    for pattern in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%dT%H:%M'):
        try:
            dt = datetime.datetime.strptime(s[:19], pattern)
            break
        except ValueError:
            continue
    if dt is None:
        return s
    diff = datetime.datetime.now() - dt
    secs = max(0, int(diff.total_seconds()))
    if secs < 60:
        return 'just now'
    mins = secs // 60
    if mins < 60:
        return f"{mins} minute{'s' if mins != 1 else ''}"
    hours = mins // 60
    if hours < 24:
        return f"{hours} hour{'s' if hours != 1 else ''}"
    days = hours // 24
    return f"{days} day{'s' if days != 1 else ''}"


def _eval_condition(cond_str, context):
    cond = cond_str.strip()
    if cond.startswith('not '):
        return not _eval_condition(cond[4:], context)

    for op in ('==', '!='):
        if op in cond:
            left_expr, right_expr = cond.split(op, 1)
            left_val = _resolve_path(left_expr, context)
            right_val = _resolve_path(right_expr, context)
            if isinstance(left_val, int) and isinstance(right_val, str) and right_val.isdigit():
                right_val = int(right_val)
            elif isinstance(right_val, int) and isinstance(left_val, str) and left_val.isdigit():
                left_val = int(left_val)
            return (left_val == right_val) if op == '==' else (left_val != right_val)

    return bool(_resolve_path(cond, context))


def _split_top_level(expr):
    """Split variable expression on '|' outside of quoted strings."""
    parts = []
    cur = []
    quote = None
    for ch in expr:
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = None
        else:
            if ch in ('"', "'"):
                quote = ch
                cur.append(ch)
            elif ch == '|':
                parts.append(''.join(cur))
                cur = []
            else:
                cur.append(ch)
    parts.append(''.join(cur))
    return parts


class _NodeList(list):
    def render(self, context):
        return ''.join(node.render(context) for node in self)


class _TextNode:
    def __init__(self, text):
        self.text = text

    def render(self, context):
        return self.text


class _VarNode:
    def __init__(self, expr):
        parts = _split_top_level(expr.strip())
        self.var_expr = parts[0].strip()
        self.filters = parts[1:]

    def render(self, context):
        val = _resolve_path(self.var_expr, context)
        rendered = _apply_filters(val, self.filters)
        return html.escape(rendered, quote=True)


class _IfNode:
    def __init__(self, branches):
        # branches: list of (cond_str_or_None, NodeList)
        self.branches = branches

    def render(self, context):
        for cond_str, nodelist in self.branches:
            if cond_str is None or _eval_condition(cond_str, context):
                return nodelist.render(context)
        return ''


class _ForNode:
    def __init__(self, var_name, iterable_expr, body_nodes, empty_nodes):
        self.var_name = var_name
        self.iterable_expr = iterable_expr
        self.body_nodes = body_nodes
        self.empty_nodes = empty_nodes

    def render(self, context):
        items = _resolve_path(self.iterable_expr, context)
        if isinstance(items, str):
            items = list(items)
        elif items is None:
            items = []
        else:
            items = list(items)

        if not items:
            return self.empty_nodes.render(context)

        total = len(items)
        out = []
        prev_var = context.get(self.var_name, None)
        had_var = self.var_name in context
        prev_loop = context.get('forloop', None)
        had_loop = 'forloop' in context

        try:
            for idx, item in enumerate(items):
                context[self.var_name] = item
                context['forloop'] = {
                    'counter': idx + 1,
                    'counter0': idx,
                    'first': idx == 0,
                    'last': idx == total - 1,
                }
                out.append(self.body_nodes.render(context))
        finally:
            if had_var:
                context[self.var_name] = prev_var
            else:
                context.pop(self.var_name, None)
            if had_loop:
                context['forloop'] = prev_loop
            else:
                context.pop('forloop', None)

        return ''.join(out)


class _TagNode:
    URL_MAP = {
        'home': '/',
        'about': '/about/',
        'contact': '/contact/',
        'register': '/register/',
        'login': '/login/',
        'logout': '/logout/',
        'search': '/search/',
        'my_bookings': '/my-bookings/',
        'admin_dashboard': '/admin-dashboard/',
        'admin_fleet': '/admin-fleet/',
        'admin_bookings': '/admin-bookings/',
        'admin_users': '/admin-users/',
        'admin_messages': '/admin-messages/',
    }

    DYNAMIC_URL_MAP = {
        'book_flight': '/book/{arg}/',
        'reservation_detail': '/reservation/{arg}/',
        'admin_edit_flight': '/admin-edit-flight/{arg}/',
        'admin_complete_booking': '/admin-complete-booking/{arg}/',
        'admin_delete_booking': '/admin-delete-booking/{arg}/',
        'admin_delete_message': '/admin-delete-message/{arg}/',
        'admin_toggle_user': '/admin-toggle-user/{arg}/',
    }

    def __init__(self, tag_content):
        self.tag_content = tag_content.strip()

    def render(self, context):
        tag = self.tag_content
        if tag == 'load static':
            return ''
        if tag == 'csrf_token':
            token = html.escape(str(context.get('csrf_token', '')), quote=True)
            return f'<input type="hidden" name="csrf_token" value="{token}">'

        static_match = re.match(r"^static\s+['\"](.*?)['\"]$", tag)
        if static_match:
            return f"/static/{static_match.group(1)}"

        now_match = re.match(r"^now\s+['\"](.*?)['\"]$", tag)
        if now_match:
            return datetime.datetime.now().strftime("%Y-%m-%d")

        url_match = re.match(r"^url\s+['\"](\w+)['\"](?:\s+(.*))?$", tag)
        if url_match:
            name = url_match.group(1)
            arg_expr = url_match.group(2)
            if not arg_expr:
                return self.URL_MAP.get(name, '#')
            arg_val = _resolve_path(arg_expr.strip(), context)
            template = self.DYNAMIC_URL_MAP.get(name)
            if template:
                return template.format(arg=html.escape(str(arg_val or ''), quote=True))
            return '#'

        return ''


def _parse_tokens(tokens, pos=0, stop_tags=()):
    nodes = _NodeList()
    n = len(tokens)
    while pos < n:
        tok = tokens[pos]
        if not tok:
            pos += 1
            continue
        if tok.startswith('{#'):
            pos += 1
            continue
        if tok.startswith('{{') and tok.endswith('}}'):
            nodes.append(_VarNode(tok[2:-2]))
            pos += 1
            continue
        if tok.startswith('{%') and tok.endswith('%}'):
            tag = tok[2:-2].strip()
            keyword = tag.split(None, 1)[0] if tag else ''
            if keyword in stop_tags:
                return nodes, pos, tag
            if keyword == 'if':
                branches = []
                cond = tag[2:].strip()
                body, pos, end_tag = _parse_tokens(tokens, pos + 1, ('elif', 'else', 'endif'))
                branches.append((cond, body))
                while end_tag.startswith('elif'):
                    elif_cond = end_tag[4:].strip()
                    body, pos, end_tag = _parse_tokens(tokens, pos + 1, ('elif', 'else', 'endif'))
                    branches.append((elif_cond, body))
                if end_tag == 'else':
                    else_body, pos, end_tag = _parse_tokens(tokens, pos + 1, ('endif',))
                    branches.append((None, else_body))
                pos += 1
                nodes.append(_IfNode(branches))
                continue
            if keyword == 'for':
                m = re.match(r'^for\s+(\w+)\s+in\s+(.+)$', tag)
                if m:
                    var_name, iterable_expr = m.group(1), m.group(2).strip()
                    body, pos, end_tag = _parse_tokens(tokens, pos + 1, ('empty', 'endfor'))
                    empty_nodes = _NodeList()
                    if end_tag == 'empty':
                        empty_nodes, pos, end_tag = _parse_tokens(tokens, pos + 1, ('endfor',))
                    pos += 1
                    nodes.append(_ForNode(var_name, iterable_expr, body, empty_nodes))
                    continue
            nodes.append(_TagNode(tag))
            pos += 1
            continue
        nodes.append(_TextNode(tok))
        pos += 1
    return nodes, pos, ''


def _apply_inheritance(content):
    extends_match = re.search(r'{%\s*extends\s*[\'"](.*?)[\'"]\s*%}', content)
    if not extends_match:
        return content

    base_template = extends_match.group(1)
    content = re.sub(r'{%\s*extends\s*.*?%}', '', content, count=1)

    blocks = {}
    for block_match in re.finditer(r'{%\s*block\s+(\w+)\s*%}(.*?){%\s*endblock\s*%}', content, re.DOTALL):
        blocks[block_match.group(1)] = block_match.group(2)

    base_path = os.path.join(TEMPLATES_DIR, base_template)
    with open(base_path, "r", encoding="utf-8") as f:
        base_content = f.read()

    def replace_block(m):
        name = m.group(1)
        return blocks.get(name, m.group(2))

    return re.sub(r'{%\s*block\s+(\w+)\s*%}(.*?){%\s*endblock\s*%}', replace_block, base_content, flags=re.DOTALL)


class TemplateEngine:
    @staticmethod
    def render(template_path, context=None):
        ctx = dict(context) if context else {}
        full_path = os.path.join(TEMPLATES_DIR, template_path)
        with open(full_path, "r", encoding="utf-8") as f:
            content = f.read()

        content = _apply_inheritance(content)
        tokens = TOKEN_RE.split(content)
        ast, _, _ = _parse_tokens(tokens)
        return ast.render(ctx)


class Router:
    routes = {}
    route_names = {}

    @classmethod
    def add(cls, path, handler, name=None):
        cls.routes[path] = handler
        if name:
            cls.route_names[path] = name

    @classmethod
    def match(cls, path):
        path = path.split('?')[0]

        for route_path, handler in cls.routes.items():
            pattern = route_path
            if '<int:' in pattern:
                param_match = re.search(r'<int:(\w+)>', pattern)
                if not param_match:
                    continue
                param_name = param_match.group(1)
                pattern = re.sub(r'<int:\w+>', r'([0-9]+)', pattern)
                pattern = '^' + pattern.rstrip('/') + '/?$'
                match = re.match(pattern, path)
                if match:
                    return handler, {param_name: int(match.group(1))}
            else:
                pattern = '^' + pattern.rstrip('/') + '/?$'
                if re.match(pattern, path):
                    return handler, {}

        return None, {}

    @classmethod
    def resolve_name(cls, path):
        path = path.split('?')[0]
        for route_path, name in cls.route_names.items():
            if '<int:' not in route_path:
                pattern = '^' + route_path.rstrip('/') + '/?$'
                if re.match(pattern, path):
                    return name
        return ''
