import { MessageCircleQuestion } from "lucide-react";
import type { FeynmanPersonaPayload } from "../../types/tutor";
import MarkdownMath, { InlineMath } from "../common/MarkdownMath";

type Props = { payload: FeynmanPersonaPayload; messageId: string; blockId: string };

export default function FeynmanPersonaCard({ payload, messageId, blockId }: Props) {
  return <section className="persona-card" data-message-id={messageId} data-block-id={blockId}>
    <header>
      <MessageCircleQuestion aria-hidden="true" size="1.1em"/>
      <strong>{payload.persona_name}</strong>
      <small>{payload.stance}</small>
    </header>
    <blockquote>
      <MarkdownMath content={payload.confused_statement}/>
    </blockquote>
    <p><InlineMath>{payload.guiding_prompt}</InlineMath></p>
  </section>;
}
