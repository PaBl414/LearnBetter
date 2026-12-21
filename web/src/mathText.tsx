import Markdown from "react-markdown";
import remarkMath from "remark-math";
import rehypeKatex from "rehype-katex";
import katex from "katex";
import "katex/dist/katex.min.css";
import type { Translate } from "./i18n";
import { extraFormatting, type MarkdownNode } from "./richText";

function mathWarnings(t: Translate) {
  function inspect(node: MarkdownNode, source: string) {
    if (!node.children) return;
    node.children = node.children.flatMap(child => {
      if ((child.type !== "inlineMath" && child.type !== "math") || !child.value) {
        inspect(child, source);
        return [child];
      }
      try {
        katex.renderToString(child.value, { trust: false, displayMode: child.type === "math" });
        return [child];
      } catch (error) {
        const start = child.position?.start.offset ?? 0;
        const expression = source.indexOf(child.value, start);
        const relative = typeof (error as { position?: number }).position === "number"
          ? (error as { position: number }).position : 0;
        const lines = source.slice(0, expression < 0 ? start : expression + relative).split("\n");
        const message = t("Błąd wzoru", "Formula error") + " · " +
          t("wiersz", "line") + " " + lines.length + ", " + t("kolumna", "column") + " " + (lines.at(-1)!.length + 1);
        return [child, { type: "formulaWarning", data: { hName: "span", hProperties: { className: ["formula-warning"] } },
          children: [{ type: "text", value: message }] }];
      }
    });
  }
  return (node: MarkdownNode, file: { value: unknown }) => inspect(node, String(file.value));
}

export default function MathText({ text, diagnostics }: { text: string; diagnostics?: Translate }) {
  return <Markdown skipHtml allowedElements={["p", "span", "div", "strong", "em", "u", "mark", "sub", "sup", "ul", "ol", "li", "br",
    "pre", "code", "math", "semantics", "annotation", "mrow", "mi", "mn", "mo", "msup", "msub", "mfrac", "msqrt", "mtext",
    "mtable", "mtr", "mtd", "munder", "mover", "munderover", "mstyle", "mspace", "mroot"]} unwrapDisallowed
    remarkPlugins={diagnostics ? [remarkMath, extraFormatting, [mathWarnings, diagnostics]] : [remarkMath, extraFormatting]} rehypePlugins={[[rehypeKatex, { trust: false, output: "htmlAndMathml" }]]}>{text}</Markdown>;
}

