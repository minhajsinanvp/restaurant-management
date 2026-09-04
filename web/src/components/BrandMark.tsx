import Image from "next/image";
import { brand } from "@/brand";

type BrandMarkProps = {
  size?: number;
  showName?: boolean;
  subtitle?: string;
  className?: string;
  priority?: boolean;
};

export function BrandMark({
  size = 40,
  showName = true,
  subtitle,
  className = "",
  priority = false,
}: BrandMarkProps) {
  return (
    <div className={`brand-mark${className ? ` ${className}` : ""}`}>
      <Image
        className="brand-mark-img"
        src={brand.logoSrc}
        alt={brand.name}
        width={size}
        height={size}
        priority={priority}
      />
      {showName || subtitle ? (
        <div className="brand-mark-text">
          {showName ? <strong>{brand.name}</strong> : null}
          {subtitle ? <span>{subtitle}</span> : null}
        </div>
      ) : null}
    </div>
  );
}
