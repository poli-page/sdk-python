import { defineConfig } from 'astro/config';
import { fileURLToPath } from 'node:url';
import mdx from '@astrojs/mdx';
import starlight from '@astrojs/starlight';
import { unified } from '@astrojs/markdown-remark';

import {
  PROFILES,
  polipagePreset,
  enforcePageShape,
  canonicalSlugs,
} from './src/preset/index.js';
import { withTheme } from './src/preset/theme/with-theme.js';
import { rehypeInlineCodeBreaks } from './src/preset/theme/inline-code-breaks.js';

// The preset lives at docs/src/preset/. It's vendored from the
// sdk-docs-preset reference repo; see docs/src/preset/README.md.
// The `@preset` alias is what every MDX file uses to import shared
// components (e.g. `@preset/components/ApiKeyCallout.astro`) and the
// shared CSS path (`@preset/styles/poli-page.css`).
const presetRoot = fileURLToPath(new URL('./src/preset', import.meta.url));

// The site has no home page (`/` redirects to Install), so `index.mdx` is not a
// required page. Drop it from the profile before the lint is built; the lint
// reads `requiredPages` when it runs, and `docs/src/preset/` stays untouched.
PROFILES.sdk.requiredPages = PROFILES.sdk.requiredPages.filter((p) => p !== 'index.mdx');

// The page-set lint, with the SDK profile (the default), and the theme's inline-code
// breaks. Both go in two places: `markdown.processor` handles `.md` pages, `mdx()`
// handles `.mdx` pages.
const lint = [enforcePageShape, canonicalSlugs];
const rehypePlugins = [rehypeInlineCodeBreaks];

// Run `astro build` from this folder (`npm run build` in docs/): the preset
// and the lint read the pages from the working directory.
export default defineConfig({
  site: 'https://poli-page.github.io',
  base: '/sdk-python',
  // The site has no home page: `/` goes to the Install page.
  redirects: { '/': '/sdk-python/getting-started/install/' },
  vite: {
    resolve: {
      alias: { '@preset': presetRoot },
    },
  },
  markdown: {
    processor: unified({ remarkPlugins: lint, rehypePlugins }),
  },
  integrations: [
    starlight(
      withTheme(
        polipagePreset({
          language: 'python',
          repo: 'poli-page/sdk-python',
          package: { kind: 'pypi', name: 'poli-page' },
          minRuntime: '3.11',
        }),
      ),
    ),
    // After starlight(), so Starlight uses this mdx() instead of its own.
    mdx({ optimize: true, gfm: true, remarkPlugins: lint, rehypePlugins }),
  ],
});
