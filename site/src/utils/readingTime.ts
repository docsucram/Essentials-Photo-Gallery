export function estimateReadingTime(markdownBody: string | undefined): string {
  if (!markdownBody) {
    return '1 min read';
  }

  const cleaned = markdownBody
    // Remove HTML comments
    .replace(/<!--[\s\S]*?-->/g, ' ')
    // Remove fenced code blocks
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/~~~[\s\S]*?~~~/g, ' ')
    // Remove markdown images ![alt](url) -> keep alt text
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, ' ')
    // Convert markdown links [text](url) -> text
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    // Remove bare URLs
    .replace(/https?:\/\/\S+/g, ' ')
    // Remove inline code backticks and HTML tags
    .replace(/`([^`]*)`/g, '$1')
    .replace(/<[^>]+>/g, ' ')
    // Remove common markdown punctuation markers
    .replace(/[#>*_~|[\]()-]/g, ' ');

  const words = cleaned.trim().split(/\s+/).filter(Boolean);
  const minutes = Math.max(1, Math.round(words.length / 220));
  return `${minutes} min read`;
}
