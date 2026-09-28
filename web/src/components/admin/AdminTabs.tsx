"use client";

export type AdminTab<T extends string = string> = {
  id: T;
  label: string;
  count?: number;
};

type AdminTabsProps<T extends string> = {
  tabs: AdminTab<T>[];
  value: T;
  onChange: (id: T) => void;
  label?: string;
  className?: string;
};

export function AdminTabs<T extends string>({
  tabs,
  value,
  onChange,
  label = "Sections",
  className = "",
}: AdminTabsProps<T>) {
  return (
    <div className={`admin-tabs${className ? ` ${className}` : ""}`} role="tablist" aria-label={label}>
      {tabs.map((tab) => {
        const selected = tab.id === value;
        return (
          <button
            key={tab.id}
            type="button"
            role="tab"
            id={`admin-tab-${tab.id}`}
            aria-selected={selected}
            className={`admin-tab${selected ? " is-active" : ""}`}
            onClick={() => onChange(tab.id)}
          >
            <span>{tab.label}</span>
            {typeof tab.count === "number" ? (
              <span className="admin-tab-count">{tab.count}</span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}
