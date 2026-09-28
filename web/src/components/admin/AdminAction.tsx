import type { ButtonHTMLAttributes, ComponentProps } from "react";
import Link from "next/link";

import { AdminIcon, type AdminIconName } from "./AdminIcon";

type AdminActionProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  icon: AdminIconName;
  label: string;
  showLabel?: boolean;
};

/** A consistent action target with a name for both hover and assistive technology. */
export function AdminAction({ icon, label, showLabel = false, className = "btn btn-ghost", type = "button", ...props }: AdminActionProps) {
  return (
    <button
      {...props}
      type={type}
      className={`${className} admin-action${showLabel ? " admin-action-labeled" : ""}`}
      aria-label={label}
      title={label}
    >
      <AdminIcon name={icon} />
      {showLabel ? <span>{label}</span> : null}
    </button>
  );
}

export function AdminActionLink({
  icon,
  label,
  showLabel = false,
  className = "btn btn-ghost",
  ...props
}: Omit<ComponentProps<typeof Link>, "children"> & {
  icon: AdminIconName;
  label: string;
  showLabel?: boolean;
}) {
  return (
    <Link
      {...props}
      className={`${className} admin-action${showLabel ? " admin-action-labeled" : ""}`}
      aria-label={label}
      title={label}
    >
      <AdminIcon name={icon} />
      {showLabel ? <span>{label}</span> : null}
    </Link>
  );
}
