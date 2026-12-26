import createDOMPurify from "dompurify";

const fragment = /^#[\w.:-]+$/;
const localUrl = /url\(\s*(['"]?)#([\w.:-]+)\1\s*\)/gi;

export function sanitizeAndScopeSvg(rawSvg: string, blockId: string): string {
  if (typeof window === "undefined" || !/^[\w.:-]+$/.test(blockId)) return "";
  // Private hooks: never affect Markdown, other blocks, or the host document.
  const purifier = createDOMPurify(window);
  purifier.addHook("uponSanitizeAttribute", (_, attr) => {
    const name = attr.attrName.toLowerCase();
    const value = attr.attrValue.trim();
    if (name.startsWith("on") || (name.endsWith("href") && !fragment.test(value)) ||
        /javascript:|data:text\/html|\\|\/\*/i.test(value) ||
        /url\s*\(/i.test(value.replace(localUrl, "")) ||
        (name.startsWith("data-") && !["data-step", "data-say"].includes(name))) {
      attr.keepAttr = false;
    }
  });
  const clean = purifier.sanitize(rawSvg, {
    USE_PROFILES: { svg: true, svgFilters: true },
    ADD_TAGS: ["use"],
    FORBID_TAGS: ["script", "style", "foreignObject", "image", "feImage", "a", "iframe",
      "embed", "object", "animate", "animateMotion", "animateTransform", "set", "discard"],
    FORBID_ATTR: ["style", "class", "xml:base", "tabindex", "autofocus"],
    RETURN_DOM_FRAGMENT: true,
  });
  if (!clean) return "";
  const root = clean.firstElementChild;
  if (!(root instanceof SVGSVGElement) || clean.childElementCount !== 1) return "";

  const nodes = [root, ...root.querySelectorAll("*")];
  const ids = new Map<string, string>();
  for (const node of nodes) {
    if (!node.hasAttribute("id")) continue;
    const id = node.id;
    if (!/^[\w.:-]+$/.test(id) || ids.has(id)) return "";
    node.id = `svg-${blockId}-${id}`;
    ids.set(id, node.id);
  }

  for (const node of nodes) {
    for (const attr of Array.from(node.attributes)) {
      if (attr.localName === "href") {
        const target = ids.get(attr.value.trim().slice(1));
        if (target) attr.value = "#" + target;
        else node.removeAttributeNode(attr);
      } else if (["aria-labelledby", "aria-describedby"].includes(attr.name)) {
        attr.value = attr.value.split(/\s+/).map(id => ids.get(id)).filter(Boolean).join(" ");
      } else if (/url\s*\(/i.test(attr.value)) {
        attr.value = attr.value.replace(localUrl, (_, _quote, id) =>
          ids.has(id) ? "url(#" + ids.get(id) + ")" : "none");
      }
    }
  }
  root.removeAttribute("width");
  root.removeAttribute("height");
  return root.outerHTML;
}
