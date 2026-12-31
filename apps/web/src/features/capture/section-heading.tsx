import type { ReactNode } from "react";

/**
 * 記録の詳細の、区画の見出し(やり取り、ピックアップ、反映先など)。
 *
 * @param props.children - 見出しの文。
 */
export function SectionHeading({
  children,
}: {
  children: ReactNode;
}): ReactNode {
  return (
    <h2 className="border-b border-thread pb-2 font-heading text-lg leading-none">
      {children}
    </h2>
  );
}
