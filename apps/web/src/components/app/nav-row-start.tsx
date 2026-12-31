import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";

/**
 * `NavRow` の左側。アイコン、名前、補足を並べる。
 *
 * @param props.label - 項目の名前。
 * @param props.sub - 名前の下の補足。
 * @param props.icon - 左に置く Lucide のアイコン。
 */
export function NavRowStart({
  label,
  sub,
  icon: Icon,
}: {
  label: string;
  sub?: string;
  icon?: LucideIcon;
}): ReactNode {
  return (
    <span className="flex items-center gap-3">
      {Icon ? (
        <Icon
          size={22}
          strokeWidth={1.5}
          aria-hidden="true"
          className="shrink-0 text-ink"
        />
      ) : null}
      <span className="grid gap-0.5">
        <span className="text-[15px] text-ink">{label}</span>
        {sub ? <span className="text-[13px] text-dusk">{sub}</span> : null}
      </span>
    </span>
  );
}
