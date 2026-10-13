import { execFileSync } from "node:child_process";
import path from "node:path";

import { PASSWORD, SHOP, USERS } from "./fixtures";

const API_URL = process.env.E2E_API_URL || "http://localhost:8000";
const WEB_URL = process.env.E2E_WEB_URL || "http://localhost:3000";

/**
 * 1) Fail fast if the stack is down.
 * 2) Seed the demo shop + dedicated e2e users (idempotent) via the api container,
 *    so the smoke never depends on (or changes) the demo owner's password.
 */
export default async function globalSetup() {
  for (const url of [`${API_URL}/health/`, `${WEB_URL}/pos/login`]) {
    const res = await fetch(url).catch((e: unknown) => {
      throw new Error(`E2E: ${url} unreachable — is \`docker compose up -d\` running? (${String(e)})`);
    });
    if (!res.ok) throw new Error(`E2E: ${url} returned HTTP ${res.status}`);
  }
  if (process.env.E2E_SKIP_SEED === "1") return;

  const repoRoot = path.resolve(__dirname, "..", "..");
  const compose = (args: string[], input?: string) =>
    execFileSync("docker", ["compose", "exec", "-T", "api", ...args], {
      cwd: repoRoot,
      input,
      stdio: ["pipe", "pipe", "inherit"],
      encoding: "utf8",
    });

  compose(["python", "manage.py", "bootstrap_pos_demo"]);
  const script = `
from apps.core.models import Tenant, User
t = Tenant.objects.get(slug=${JSON.stringify(SHOP)})
for login, role in ${JSON.stringify([
    [USERS.manager, "manager"],
    [USERS.cashier, "cashier"],
    [USERS.kitchen, "kitchen"],
  ])}:
    u = User.objects.filter(tenant=t, login_name=login).first()
    if u is None:
        u = User.objects.create_user(tenant=t, login_name=login, password=${JSON.stringify(PASSWORD)}, role=role)
    u.role = role
    u.is_active = True
    u.set_password(${JSON.stringify(PASSWORD)})
    u.save()
print("e2e users ready")
`;
  const out = compose(["python", "manage.py", "shell"], script);
  if (!out.includes("e2e users ready")) throw new Error(`E2E seed failed:\n${out}`);
}
