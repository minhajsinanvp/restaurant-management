import Link from "next/link";

const apps = [
  {
    href: "/pos/login",
    title: "POS",
    who: "Shop floor",
    hint: "Public login — enter shop code, or use yourshop.meelmate.in/pos",
  },
  {
    href: "/kds/login",
    title: "KDS",
    who: "Kitchen",
    hint: "Public login — shop code, or yourshop.meelmate.in/kds",
  },
  {
    href: "/admin/login",
    title: "Admin",
    who: "Shop owner",
    hint: "Public login — shop code, or yourshop.meelmate.in/admin",
  },
  {
    href: "/superadmin/login",
    title: "Superadmin",
    who: "MeelMate staff",
    hint: "Create shops and trials (no shop code)",
  },
];

export default function HubPage() {
  return (
    <main
      style={{
        minHeight: "100dvh",
        padding: "2.5rem 1.25rem",
        background: "#0f1c24",
        color: "#eef3f1",
      }}
    >
      <div style={{ maxWidth: 720, margin: "0 auto" }}>
        <h1 style={{ fontSize: "1.75rem", margin: "0 0 0.35rem" }}>MeelMate</h1>
        <p style={{ opacity: 0.7, margin: "0 0 1.5rem" }}>
          Each shop lives at <code style={{ opacity: 1 }}>{"{shopcode}.meelmate.in"}</code>.
          Hub logins below still ask for shop code; cafe hosts do not.
        </p>
        <div
          style={{
            display: "grid",
            gap: "0.85rem",
            gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
          }}
        >
          {apps.map((app) => (
            <Link
              key={app.href}
              href={app.href}
              style={{
                display: "block",
                padding: "1rem 1.1rem",
                borderRadius: 8,
                background: "#f7faf8",
                color: "#0f1c24",
                textDecoration: "none",
              }}
            >
              <strong style={{ display: "block", fontSize: "1.15rem" }}>{app.title}</strong>
              <span style={{ display: "block", fontSize: "0.8rem", opacity: 0.7 }}>
                {app.who}
              </span>
              <span style={{ display: "block", marginTop: 6, fontSize: "0.9rem" }}>
                {app.hint}
              </span>
            </Link>
          ))}
        </div>
      </div>
    </main>
  );
}
