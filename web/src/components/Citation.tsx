/** A citation, leading to the paper on its own site when the source gives a link. */
export function Citation({ text, url }: { text: string; url?: string | null }) {
  if (!url) return <>{text}</>;
  return (
    <a href={url} target="_blank" rel="noreferrer noopener">
      {text}
    </a>
  );
}
