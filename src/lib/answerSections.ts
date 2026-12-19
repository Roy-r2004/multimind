import type { Element, Root, RootContent } from "hast";

const HEADING = /^h[1-6]$/;

/**
 * Rehype plugin: wraps each top-level heading and the content up to the next heading in a
 * `div`, so a sticky heading stays while its own section is read and is then pushed away.
 * Only wrappers are added; the text (which selection pins are stored against) is untouched.
 */
export function groupAnswerSections() {
  return (tree: Root) => {
    const grouped: RootContent[] = [];
    let section: Element | null = null;
    for (const node of tree.children) {
      if (node.type === "element" && HEADING.test(node.tagName)) {
        section = {
          type: "element",
          tagName: "div",
          properties: { dataAnswerSection: node.tagName },
          children: [node],
        };
        grouped.push(section);
      } else if (section && node.type !== "doctype") {
        section.children.push(node);
      } else {
        grouped.push(node);
      }
    }
    tree.children = grouped;
  };
}
