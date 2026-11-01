import ReactMarkdown, { type Components } from "react-markdown";

/** Model output is untrusted: a planted note can steer it into writing a tracking image or an
 *  outbound link that would carry conversation data away. No images, raw HTML or outbound links
 *  are ever rendered; in-page links ("#cite-1") are left to the caller. */
const BLOCKED = ["img", "iframe", "script", "style", "video", "audio", "source", "object", "embed"];

const textOnlyLink: Components["a"] = ({ href, children }) =>
  href?.startsWith("#") ? <a href={href}>{children}</a> : <span>{children}</span>;

export function SafeMarkdown({ children, components }: { children: string; components?: Components }) {
  return (
    <ReactMarkdown
      skipHtml
      disallowedElements={BLOCKED}
      unwrapDisallowed={false}
      components={{ a: textOnlyLink, ...components }}
    >
      {children}
    </ReactMarkdown>
  );
}
