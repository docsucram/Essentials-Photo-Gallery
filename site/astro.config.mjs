import { defineConfig } from 'astro/config';

export default defineConfig({
  output: 'static',
  site: process.env.SITE_URL || 'https://docsucram.github.io',
  base: process.env.SITE_BASE || '/Essentials-Photo-Gallery',
  trailingSlash: 'ignore',
});
