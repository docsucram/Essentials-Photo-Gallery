/**
 * Join a site-relative path with Astro's BASE_URL without producing double slashes.
 * Supports both subpath hosting (e.g. /Essentials-Photo-Gallery) and root domain hosting (/).
 */
export function withBase(path: string): string {
  if (
    path.startsWith('http://') ||
    path.startsWith('https://') ||
    path.startsWith('mailto:') ||
    path.startsWith('#')
  ) {
    return path;
  }

  const rawBase = import.meta.env.BASE_URL || '/';
  const cleanBase = rawBase.replace(/\/+$/, '');
  const cleanPath = path.replace(/^\/+/, '');

  if (!cleanPath) {
    return cleanBase ? `${cleanBase}/` : '/';
  }

  return `${cleanBase}/${cleanPath}`;
}
