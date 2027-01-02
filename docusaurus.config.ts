import type {Config} from '@docusaurus/types';
import type * as Preset from '@docusaurus/preset-classic';
import {waasPrism} from './src/prismThemes';

const config: Config = {
  title: 'WaaS',
  tagline: 'Kubernetes-native Workspace-as-a-Service — full remote desktops from any browser',
  favicon: 'img/favicon.svg',

  // GitHub Pages project site: https://xorhub.github.io/website/
  url: 'https://xorhub.github.io',
  baseUrl: '/website/',
  organizationName: 'XoRHub',
  projectName: 'website',
  trailingSlash: false,

  onBrokenLinks: 'throw',

  i18n: {
    defaultLocale: 'en',
    locales: ['en'],
  },

  markdown: {
    mermaid: true,
    hooks: {
      onBrokenMarkdownLinks: 'throw',
    },
  },
  themes: [
    '@docusaurus/theme-mermaid',
    [
      // Local full-text search — no external service, the index is
      // built at build time and served as static files (GitHub Pages
      // friendly). Opens with Ctrl+K / ⌘K (searchBarShortcutKeymap
      // "mod+k", the plugin default, kept explicit on purpose).
      '@easyops-cn/docusaurus-search-local',
      {
        hashed: true,
        indexBlog: false,
        docsRouteBasePath: '/',
        explicitSearchResultPath: true,
        searchBarShortcut: true,
        searchBarShortcutHint: true,
        searchBarShortcutKeymap: 'mod+k',
      },
    ],
  ],

  presets: [
    [
      'classic',
      {
        docs: {
          // Docs-only mode: the documentation is the site.
          routeBasePath: '/',
          sidebarPath: './sidebars.ts',
          editUrl: 'https://github.com/XoRHub/website/tree/main/',
          // "current" (docs/) tracks WaaS main and is served under
          // /next/; the newest versioned cut (made when waas tags a
          // release — see CONTRIBUTING.md) is the default the site
          // serves at /.
          versions: {
            current: {
              label: 'Next',
              banner: 'unreleased',
            },
          },
        },
        blog: false,
        theme: {
          customCss: './src/css/custom.css',
        },
      } satisfies Preset.Options,
    ],
  ],

  themeConfig: {
    image: 'img/social-card.png',
    // As the portal: the theme of the system until the reader picks one.
    colorMode: {respectPrefersColorScheme: true},
    navbar: {
      // The product's own logo, copied from waas/frontend/public/logos/
      // with the same pairing as its BrandLogo component: the ink one on
      // light, the white one in dark. No navbar title: the logo says it.
      logo: {
        alt: 'WaaS',
        src: 'img/logos/waas-light.svg',
        srcDark: 'img/logos/waas-dark.svg',
        width: 108,
        height: 32,
      },
      items: [
        {
          type: 'docSidebar',
          sidebarId: 'docs',
          position: 'left',
          label: 'Documentation',
        },
        {
          type: 'docsVersionDropdown',
          position: 'right',
        },
        {
          href: 'https://github.com/XoRHub/waas',
          label: 'WaaS',
          position: 'right',
        },
        {
          href: 'https://github.com/XoRHub/waas-workspace-images',
          label: 'Images',
          position: 'right',
        },
      ],
    },
    footer: {
      // The WaaS mark inside the XoRHub one, as at the foot of the portal.
      logo: {
        alt: '',
        src: 'img/logos/xorhub-waas-light.svg',
        srcDark: 'img/logos/xorhub-waas-dark.svg',
        width: 28,
        height: 28,
      },
      links: [
        {
          title: 'Documentation',
          items: [
            {label: 'Quickstart', to: '/quickstart'},
            {label: 'Installation', to: '/installation'},
            {label: 'CRD reference', to: '/reference/crds'},
          ],
        },
        {
          title: 'Source',
          items: [
            {label: 'XoRHub/waas', href: 'https://github.com/XoRHub/waas'},
            {label: 'XoRHub/waas-workspace-images', href: 'https://github.com/XoRHub/waas-workspace-images'},
            {label: 'XoRHub/waas-core-images', href: 'https://github.com/XoRHub/waas-core-images'},
            {label: 'This site', href: 'https://github.com/XoRHub/website'},
          ],
        },
      ],
      copyright: `<strong>WaaS by XoRHub</strong>. Apache-2.0 — community edition, free forever. Built with Docusaurus.`,
    },
    // Measured with the font they show in; their colors are in custom.css.
    mermaid: {options: {fontFamily: "'Atkinson Hyperlegible Next', system-ui, sans-serif"}},
    prism: {
      theme: waasPrism,
      darkTheme: waasPrism,
      additionalLanguages: ['bash', 'yaml', 'docker', 'json'],
    },
  } satisfies Preset.ThemeConfig,
};

export default config;
