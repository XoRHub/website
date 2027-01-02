import type {PrismTheme} from 'prism-react-renderer';

/** Code in the colors of the site (src/css/custom.css): one theme for both
 * modes, since the variables follow the mode by themselves. */
export const waasPrism: PrismTheme = {
  plain: {color: 'var(--waas-ink)', backgroundColor: 'var(--waas-code-bg)'},
  styles: [
    {types: ['comment', 'prolog', 'cdata'], style: {color: 'var(--waas-muted)', fontStyle: 'italic'}},
    {types: ['atrule', 'attr-name', 'property', 'tag', 'function', 'selector'], style: {color: 'var(--waas-code-key)'}},
    {types: ['string', 'attr-value', 'char', 'number', 'boolean', 'constant', 'variable', 'regex', 'url'], style: {color: 'var(--waas-code-value)'}},
    {types: ['keyword', 'builtin', 'important', 'class-name'], style: {color: 'var(--waas-code-word)', fontWeight: 'bold'}},
    {types: ['inserted'], style: {color: 'var(--waas-ok-fg)'}},
    {types: ['deleted'], style: {color: 'var(--waas-error-fg)'}},
  ],
};
