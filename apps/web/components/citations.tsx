import { Fragment } from "react";

import type { Inline, Source } from "@/lib/assistant";

/** A citation such as "FIN-01 §3", linked to the SOP in Drive when it has a link. */
export function SourceLink({ source, tag }: { source: Source | null; tag: string }) {
  const className =
    "inline-block whitespace-nowrap rounded-md bg-brand-50 px-1.5 py-px text-xs font-semibold text-brand";
  const label = source?.section ? `${source.title}, ${source.section}` : (source?.title ?? tag);
  return source?.link ? (
    <a href={source.link} target="_blank" rel="noreferrer" title={label} className={`${className} hover:underline`}>
      {tag}
    </a>
  ) : (
    <span title={label} className={className}>
      {tag}
    </span>
  );
}

/** Text, **bold** and citations, as `inline` splits them. */
export function Parts({ parts }: { parts: Inline[] }) {
  return parts.map((p, i) =>
    p.kind === "bold" ? (
      <strong key={i} className="font-semibold">
        {p.text}
      </strong>
    ) : p.kind === "cite" ? (
      <Fragment key={i}>
        {" "}
        <SourceLink source={p.source} tag={p.tag} />
      </Fragment>
    ) : (
      <Fragment key={i}>{p.text}</Fragment>
    ),
  );
}
