import fs from 'node:fs';
import path from 'node:path';
import { marked } from 'marked';
import { withBase } from './paths';

export interface ReleaseEntry {
  id: string;
  version: string;
  heading: string;
  html: string;
}

function readReleasesMarkdown(): string {
  const candidates = [
    path.resolve(process.cwd(), '..', 'RELEASES.md'),
    path.resolve(process.cwd(), 'RELEASES.md'),
  ];
  for (const candidate of candidates) {
    if (fs.existsSync(candidate)) {
      return fs.readFileSync(candidate, 'utf-8');
    }
  }
  throw new Error(`Could not locate RELEASES.md (checked: ${candidates.join(', ')})`);
}

function slugifyVersion(version: string): string {
  return version
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');
}

function rewriteImagePaths(markdown: string): string {
  const imagesPrefix = withBase('images/');
  return markdown
    .replace(/\]\(docs\/images\/([^)]+)\)/g, (_match, relPath: string) => `](${imagesPrefix}${relPath})`)
    .replace(/src="docs\/images\/([^"]+)"/g, (_match, relPath: string) => `src="${imagesPrefix}${relPath}"`);
}

let cachedReleases: ReleaseEntry[] | null = null;

export function getReleases(): ReleaseEntry[] {
  if (cachedReleases) {
    return cachedReleases;
  }

  const raw = readReleasesMarkdown().replace(/\r\n/g, '\n');
  const headingRegex = /^##\s+(.+)$/gm;
  const matches = Array.from(raw.matchAll(headingRegex));

  const releases: ReleaseEntry[] = matches.map((match, index) => {
    const heading = match[1].trim();
    const startIdx = (match.index ?? 0) + match[0].length;
    const endIdx = index + 1 < matches.length ? (matches[index + 1].index ?? raw.length) : raw.length;
    let body = raw.slice(startIdx, endIdx).trim();
    body = body.replace(/\n---\s*$/, '').trim();

    const versionMatch = heading.match(/v\d+\.\d+(?:\.\d+)?(?:\s*\([^)]+\))?/i);
    const version = versionMatch ? versionMatch[0].trim() : heading;
    const id = slugifyVersion(version);

    const rewrittenBody = rewriteImagePaths(body);
    const renderedHtml = marked.parse(rewrittenBody, { async: false, gfm: true }) as string;

    // Add data-lightbox="true" to release screenshots so clicking opens the native <dialog> viewer
    const enhancedHtml = renderedHtml.replace(
      /<img\s+([^>]*?)>/g,
      '<img $1 loading="lazy" data-lightbox="true">'
    );

    return {
      id,
      version,
      heading,
      html: enhancedHtml,
    };
  });

  cachedReleases = releases;
  return releases;
}

export function getLatestRelease(): ReleaseEntry {
  const releases = getReleases();
  if (releases.length === 0) {
    throw new Error('No release headings found in RELEASES.md');
  }
  return releases.find((r) => !/\(pre-?release\)/i.test(r.heading)) ?? releases[0];
}
