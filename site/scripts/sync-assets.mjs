import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const siteDir = path.resolve(__dirname, '..');
const repoRoot = path.resolve(siteDir, '..');

const srcImagesDir = path.join(repoRoot, 'docs', 'images');
const destImagesDir = path.join(siteDir, 'public', 'images');
const srcIconPath = path.join(repoRoot, 'resources', 'icons', 'essentials_photo_gallery.png');
const destIconPath = path.join(siteDir, 'public', 'app-icon.png');

if (!fs.existsSync(srcImagesDir)) {
  console.error(`[sync-assets] Missing source images directory: ${srcImagesDir}`);
  process.exit(1);
}

if (!fs.existsSync(srcIconPath)) {
  console.error(`[sync-assets] Missing source app icon: ${srcIconPath}`);
  process.exit(1);
}

fs.mkdirSync(path.join(siteDir, 'public'), { recursive: true });
fs.rmSync(destImagesDir, { recursive: true, force: true });
fs.cpSync(srcImagesDir, destImagesDir, { recursive: true });
fs.copyFileSync(srcIconPath, destIconPath);

let imageCount = 0;
function countFiles(dir) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (entry.isDirectory()) {
      countFiles(path.join(dir, entry.name));
    } else if (entry.isFile()) {
      imageCount += 1;
    }
  }
}
countFiles(destImagesDir);

console.log(`[sync-assets] Synced ${imageCount} images and app-icon.png into site/public/`);
