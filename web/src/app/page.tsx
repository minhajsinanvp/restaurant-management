import Link from "next/link";
import Image from "next/image";
import { brand } from "@/brand";
import "./landing.css";

const modules = [
  { icon: "smartphone", name: "Staff app", desc: "Take orders from the floor" },
  { icon: "table_restaurant", name: "Tables", desc: "Track table status live" },
  { icon: "restaurant_menu", name: "Menu", desc: "Categories and items" },
  { icon: "receipt_long", name: "Orders", desc: "Floor to served flow" },
  { icon: "payments", name: "Billing", desc: "Close bills and payments" },
  { icon: "print", name: "Printing", desc: "Kitchen ticket queue" },
  { icon: "assessment", name: "Reports", desc: "Daily revenue snapshot" },
  { icon: "badge", name: "Staff", desc: "Roles and PIN login" },
];

export default function HomePage() {
  return (
    <main className="landing">
      <div className="landing-inner">
        <Image
          className="landing-logo"
          src={brand.logoSrc}
          alt={brand.name}
          width={96}
          height={96}
          priority
        />
        <p className="landing-company">{brand.company}</p>
        <h1 className="landing-title">{brand.name}</h1>
        <p className="landing-tagline">{brand.tagline}</p>
        <Link className="landing-btn" href="/login">
          Restaurant login
        </Link>
      </div>

      <section className="features-card" aria-label="Core modules">
        <h2 className="features-card-title">Core modules</h2>
        <p className="features-card-lede">
          Everything a cafe or restaurant needs to run service — in one place.
        </p>
        <ul className="features-grid">
          {modules.map((m) => (
            <li key={m.name} className="feature-item">
              <span className="material-symbols-outlined feature-icon">{m.icon}</span>
              <div>
                <strong>{m.name}</strong>
                <span>{m.desc}</span>
              </div>
            </li>
          ))}
        </ul>
      </section>

      <footer className="landing-footer">
        <p>© {new Date().getFullYear()} {brand.company}</p>
      </footer>
    </main>
  );
}
