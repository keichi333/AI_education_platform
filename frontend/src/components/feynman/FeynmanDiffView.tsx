import { InlineMath } from "../common/MarkdownMath";
import { memo, useMemo, useState } from "react";
import { ZoomIn, ZoomOut } from "lucide-react";
import type { FeynmanDiffPayload } from "../../types/tutor";
import { sanitizeAndScopeSvg } from "../visuals/svgSanitize";

function Diagram({ title, svg, scope }: { title: string; svg: string; scope: string }) {
  const markup = useMemo(() => ({ __html: sanitizeAndScopeSvg(svg, scope) }), [svg, scope]);
  return <figure>
    <figcaption>{title}</figcaption>
    {markup.__html ? <div className="model-picture" dangerouslySetInnerHTML={markup}/>
      : <small>图解暂时无法显示。</small>}
  </figure>;
}

export default memo(function FeynmanDiffView({ messageId, blockId, payload }: {
  messageId: string; blockId: string; payload: FeynmanDiffPayload;
}) {
  const [expanded, setExpanded] = useState(false);
  const zoomLabel = expanded ? "恢复图解大小" : "放大图解";
  const points = [
    ["已讲清", payload.covered_points],
    ["待补充", payload.missing_points],
    ["需修正", payload.misconceptions],
  ] as const;
  return <section className="visual-card feynman-diff" data-message-id={messageId} data-block-id={blockId}>
    <div className="spread">
      <h3><InlineMath>{payload.title}</InlineMath></h3>
      <button className="icon-button" aria-label={zoomLabel} title={zoomLabel}
        onClick={() => setExpanded(value => !value)}>
        {expanded ? <ZoomOut size={17}/> : <ZoomIn size={17}/>}
      </button>
    </div>
    <p><InlineMath>{payload.summary}</InlineMath></p>
    {points.map(([label, list]) => list.length > 0 && <div className="model-points" key={label}>
      <strong>{label}</strong><ul>{list.map((item, i) => <li key={i}>{item}</li>)}</ul>
    </div>)}
    <div className="model-grid" data-expanded={expanded}>
      <Diagram title="图 1 · 你讲的模型" svg={payload.learner_model_svg} scope={blockId + ":learner"}/>
      {payload.standard_model_svg && <Diagram title="图 2 · 修正后的标准模型"
        svg={payload.standard_model_svg} scope={blockId + ":standard"}/>}
    </div>
  </section>;
});
