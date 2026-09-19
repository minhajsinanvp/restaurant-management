#!/usr/bin/env python3
"""Assemble unified Next.js app at web/ from pos/, admin/, kds/."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
SRC = WEB / "src"


def copytree(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)


def rewrite_file(path: Path, replacements: list[tuple[str, str]]) -> None:
    text = path.read_text()
    for old, new in replacements:
        text = text.replace(old, new)
    path.write_text(text)


def walk_rewrite(folder: Path, replacements: list[tuple[str, str]]) -> None:
    for path in folder.rglob("*"):
        if path.suffix in {".ts", ".tsx", ".css"}:
            rewrite_file(path, replacements)


def strip_html_layout(path: Path, shell_class: str, brand_import: str) -> None:
    text = path.read_text()
    text = text.replace('import { brand } from "@/lib/brand";', brand_import)
    text = re.sub(
        r"export default function \w+\(\{\s*children,\s*\}: Readonly<\{ children: React\.ReactNode \}>\s*\) \{\s*return \(\s*<html lang=\"en\" className=\{`\$\{display\.variable\} \$\{body\.variable\}`}>\s*<body>\{children\}</body>\s*</html>\s*\);\s*\}",
        f"""export default function SectionLayout({{
  children,
}}: Readonly<{{ children: React.ReactNode }}> ) {{
  return (
    <div className={{`${{display.variable}} ${{body.variable}} {shell_class}`}}>
      {{children}}
    </div>
  );
}}""",
        text,
        flags=re.S,
    )
    path.write_text(text)


def scope_css(path: Path, shell: str) -> None:
    text = path.read_text()
    text = text.replace("html,\nbody {", f".{shell} {{")
    text = text.replace("html,\r\nbody {", f".{shell} {{")
    # some files may be `html, body {` one line
    text = text.replace("html, body {", f".{shell} {{")
    path.write_text(text)


def main() -> None:
    if WEB.exists():
        shutil.rmtree(WEB)
    SRC.mkdir(parents=True)

    # libs + components
    copytree(ROOT / "pos/src/lib", SRC / "lib/pos")
    copytree(ROOT / "kds/src/lib", SRC / "lib/kds")
    copytree(ROOT / "admin/src/lib", SRC / "lib/admin")
    copytree(ROOT / "pos/src/components", SRC / "components/pos")
    copytree(ROOT / "admin/src/components", SRC / "components/admin")

    walk_rewrite(
        SRC / "lib/pos",
        [('@/lib/', '@/lib/pos/'), ('@/components/', '@/components/pos/')],
    )
    walk_rewrite(
        SRC / "lib/kds",
        [('@/lib/', '@/lib/kds/')],
    )
    walk_rewrite(
        SRC / "lib/admin",
        [('@/lib/', '@/lib/admin/'), ('@/components/', '@/components/admin/')],
    )
    walk_rewrite(
        SRC / "components/pos",
        [('@/lib/', '@/lib/pos/'), ('@/components/', '@/components/pos/')],
    )
    walk_rewrite(
        SRC / "components/admin",
        [
            ('@/lib/', '@/lib/admin/'),
            ('@/components/', '@/components/admin/'),
            ('href="/', 'href="/admin/'),
            ('pathname === "/"', 'pathname === "/admin" || pathname === "/admin/"'),
            ('pathname.startsWith("/', 'pathname.startsWith("/admin/'),
            ('router.replace("/login")', 'router.replace("/admin/login")'),
        ],
    )
    # AdminShell href="/admin/admin/ if double - check href="/admin/" from href="/"
    shell = SRC / "components/admin/AdminShell.tsx"
    t = shell.read_text()
    t = t.replace('href="/admin/"', 'href="/admin"')
    t = t.replace('pathname.startsWith("/admin/admin/', 'pathname.startsWith("/admin/')
    shell.write_text(t)

    # pages
    copytree(ROOT / "pos/src/app", SRC / "app/pos")
    copytree(ROOT / "kds/src/app", SRC / "app/kds")
    copytree(ROOT / "admin/src/app", SRC / "app/admin")

    # superadmin from ops
    ops_login = SRC / "app/admin/ops/login/page.tsx"
    ops_home = SRC / "app/admin/ops/page.tsx"
    (SRC / "app/superadmin/login").mkdir(parents=True)
    shutil.copy(ops_login, SRC / "app/superadmin/login/page.tsx")
    shutil.copy(ops_home, SRC / "app/superadmin/page.tsx")
    shutil.rmtree(SRC / "app/admin/ops")

    pos_routes = [
        ('@/lib/', '@/lib/pos/'),
        ('@/components/', '@/components/pos/'),
        ('router.replace("/login")', 'router.replace("/pos/login")'),
        ('router.replace("/floor")', 'router.replace("/pos/floor")'),
        ('router.push("/floor")', 'router.push("/pos/floor")'),
        ('href="/login"', 'href="/pos/login"'),
        ('href="/floor"', 'href="/pos/floor"'),
        ('href="/account"', 'href="/pos/account"'),
        ('href="/ticket', 'href="/pos/ticket'),
        ('href="/receipt', 'href="/pos/receipt'),
        ('token ? "/floor" : "/login"', 'token ? "/pos/floor" : "/pos/login"'),
    ]
    kds_routes = [
        ('@/lib/', '@/lib/kds/'),
        ('router.replace("/login")', 'router.replace("/kds/login")'),
        ('router.replace("/board")', 'router.replace("/kds/board")'),
        ('href="/account"', 'href="/kds/account"'),
        ('href="/board"', 'href="/kds/board"'),
        ('session.token ? "/board" : "/login"', 'session.token ? "/kds/board" : "/kds/login"'),
    ]
    admin_routes = [
        ('@/lib/', '@/lib/admin/'),
        ('@/components/', '@/components/admin/'),
        ('router.replace("/login")', 'router.replace("/admin/login")'),
        ('router.replace("/")', 'router.replace("/admin")'),
        ('href="/ops/login"', 'href="/superadmin/login"'),
        ('href="/login"', 'href="/admin/login"'),
        ('href="/tables"', 'href="/admin/tables"'),
        ('href="/menu"', 'href="/admin/menu"'),
        ('href="/staff"', 'href="/admin/staff"'),
        ('href="/inventory"', 'href="/admin/inventory"'),
        ('href="/reports"', 'href="/admin/reports"'),
        ('href="/purchase-orders"', 'href="/admin/purchase-orders"'),
        ('href="/suppliers"', 'href="/admin/suppliers"'),
        ('href="/receive"', 'href="/admin/receive"'),
        ('Link href="/admin"', 'Link href="/admin"'),
    ]
    super_routes = [
        ('@/lib/', '@/lib/admin/'),
        ('router.replace("/ops")', 'router.replace("/superadmin")'),
        ('router.replace("/ops/login")', 'router.replace("/superadmin/login")'),
        ('href="/ops"', 'href="/superadmin"'),
        ('href="/login"', 'href="/admin/login"'),
        ('href={`/login?', 'href={`/admin/login?'),
        ('ownerLoginHref = created\n    ? `/login?', 'ownerLoginHref = created\n    ? `/admin/login?'),
    ]

    walk_rewrite(SRC / "app/pos", pos_routes)
    walk_rewrite(SRC / "app/kds", kds_routes)
    walk_rewrite(SRC / "app/admin", admin_routes)
    walk_rewrite(SRC / "app/superadmin", super_routes)

    # leftover admin hrefs
    for path in (SRC / "app/admin").rglob("*.tsx"):
        t = path.read_text()
        t = t.replace('href="/branches"', 'href="/admin/branches"')
        t = t.replace('href="/reservations"', 'href="/admin/reservations"')
        t = t.replace('href="/waste"', 'href="/admin/waste"')
        t = t.replace('href="/tax"', 'href="/admin/tax"')
        t = t.replace('href="/shifts"', 'href="/admin/shifts"')
        t = t.replace('href="/account"', 'href="/admin/account"')
        t = t.replace('href="/transfer"', 'href="/admin/transfer"')
        t = t.replace('href="/receive"', 'href="/admin/receive"')
        path.write_text(t)

    for layout, shell, brand in [
        (SRC / "app/pos/layout.tsx", "pos-shell", 'import { brand } from "@/lib/pos/brand";'),
        (SRC / "app/kds/layout.tsx", "kds-shell", 'import { brand } from "@/lib/kds/brand";'),
        (SRC / "app/admin/layout.tsx", "admin-shell", 'import { brand } from "@/lib/admin/brand";'),
    ]:
        strip_html_layout(layout, shell, brand)

    scope_css(SRC / "app/pos/globals.css", "pos-shell")
    scope_css(SRC / "app/kds/globals.css", "kds-shell")
    scope_css(SRC / "app/admin/globals.css", "admin-shell")

    # public
    copytree(ROOT / "pos/public", WEB / "public")

    print("assembled", WEB)


if __name__ == "__main__":
    main()
