import Link from "next/link";

export function ViewLinks({
  label,
  path,
  views,
  current,
}: {
  label: string;
  path: string;
  views: ReadonlyArray<readonly [string, string]>;
  current: string;
}) {
  return (
    <nav
      aria-label={label}
      className="flex flex-wrap gap-x-7 border-b border-rule sm:gap-x-12"
    >
      {views.map(([view, text]) => (
        <Link
          key={view}
          href={`${path}?view=${view}`}
          scroll={false}
          aria-current={current === view ? "page" : undefined}
          className={`border-b-2 px-1 py-2 text-sm font-semibold ${current === view ? "border-accent text-board" : "border-transparent text-secondary hover:text-board"}`}
        >
          {text}
        </Link>
      ))}
    </nav>
  );
}
