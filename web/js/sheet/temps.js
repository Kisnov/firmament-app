// What is said of moving a subtitle, without the page.
import { num } from '../ui.js';

export const step = v => `${num(Math.abs(v) / 1000, 2)} s més ${v < 0 ? 'aviat' : 'tard'}`;
/** How far a line begins from the one beside it. */
export const apart = gap => gap == null ? 'Cap línia a prop' : Math.abs(gap) <= .25 ? 'Comencen alhora' : `Comença ${num(Math.abs(gap), 1)} s ${gap < 0 ? 'abans' : 'després'}`;
/** The one that is most likely to help: the same language, not only the forced ones, and with more lines. */
export const partner = (ours, t) => [...ours].sort((a, b) => a.forced - b.forced || (b.language === t?.language) - (a.language === t?.language) || (b.events ?? 0) - (a.events ?? 0))[0];
