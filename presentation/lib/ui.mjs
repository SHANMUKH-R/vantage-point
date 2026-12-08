// Small helpers shared by every slide. Shell, cards and controls come from Sesama UI.
import { runeIcon } from '../vendor/sesama-ui/src/icons/rune-icons.mjs';
import { contentSection } from '../vendor/sesama-ui/src/index.mjs';

export const icon = (name, size = 16) => runeIcon(name, size);
export const esc = value => String(value ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
export const facts = rows => `<dl class="pt-facts">${rows.map(([key, value]) => `<dt>${esc(key)}</dt><dd>${esc(value)}</dd>`).join('')}</dl>`;
export const table = (head, rows, oursColumn = -1) => `<table class="pt-table"><thead><tr>${head.map(h => `<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.map(row => `<tr>${row.map((cell, i) => `<td${i === oursColumn ? ' class="pt-ours-cell"' : ''}>${esc(cell)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;

const list = (items, kind) => (items?.length ? `<ul class="pt-points pt-points-${kind}">${items.map(text => `<li>${esc(text)}</li>`).join('')}</ul>` : '');

// The panels beside the terminal: what to watch on screen, and what to say while it runs.
export function sidePanels(tab) {
  return (tab.headline ? `<h3 class="pt-headline">${esc(tab.headline)}</h3>` : '')
    + (tab.lede ? `<p class="pt-lede">${esc(tab.lede)}</p>` : '')
    + (tab.watch ? `<div class="pt-watch">${contentSection({ variant: 'bordered', title: 'Watch for', content: list(tab.watch, 'watch') })}</div>` : '')
    + (tab.say ? contentSection({ variant: 'bordered', title: 'Say', content: list(tab.say, 'say') }) : '')
    + (tab.note ? `<p class="pt-note">${esc(tab.note)}</p>` : '');
}
