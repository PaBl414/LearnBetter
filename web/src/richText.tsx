import Markdown from "react-markdown";

export type MarkdownNode = { type: string; value?: string; children?: MarkdownNode[];
  position?: { start: { offset?: number } }; data?: { hName: string; hProperties?: object } };
const markers: Record<string, string> = { "++": "u", "==": "mark", "~": "sub", "^": "sup" };
export function extraFormatting() {
  const pattern = /(\+\+|==|~|\^)([^\n]+?)\1/g;
  function transform(node: MarkdownNode) {
    if (!node.children) return;
    node.children = node.children.flatMap(child => {
      if (child.type !== "text" || !child.value) { transform(child); return [child]; }
      const result: MarkdownNode[] = [];
      let start = 0;
      for (const match of child.value.matchAll(pattern)) {
        const index = match.index ?? 0;
        if (index > start) result.push({ type: "text", value: child.value.slice(start, index) });
        result.push({ type: "cardFormat", data: { hName: markers[match[1]] }, children: [{ type: "text", value: match[2] }] });
        start = index + match[0].length;
      }
      if (start < child.value.length) result.push({ type: "text", value: child.value.slice(start) });
      return result;
    });
  }
  return transform;
}

export default function RichText({ text }: { text: string }) {
  return <Markdown skipHtml allowedElements={["p", "span", "div", "strong", "em", "u", "mark", "sub", "sup",
    "ul", "ol", "li", "br", "pre", "code"]} unwrapDisallowed remarkPlugins={[extraFormatting]}>{text}</Markdown>;
}
