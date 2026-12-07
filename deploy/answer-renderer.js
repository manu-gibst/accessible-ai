import {marked} from 'marked';
import katex from 'katex';
import DOMPurify from 'dompurify';

const mathOptions = {throwOnError: false, trust: false, strict: 'ignore'};
marked.use({
  gfm: true,
  extensions: [
    {
      name: 'displayMath', level: 'block',
      start: source => source.indexOf('$$'),
      tokenizer(source) {
        const match = /^\$\$\s*\n?([\s\S]+?)\n?\s*\$\$(?:\n|$)/.exec(source);
        if (match) return {type: 'displayMath', raw: match[0], math: match[1]};
      },
      renderer: token => katex.renderToString(token.math, {...mathOptions, displayMode: true}),
    },
    {
      name: 'inlineMath', level: 'inline',
      start: source => source.indexOf('$'),
      tokenizer(source) {
        const match = /^\$(?!\$)([^$\n]+?)\$(?!\$)/.exec(source);
        if (match) return {type: 'inlineMath', raw: match[0], math: match[1]};
      },
      renderer: token => katex.renderToString(token.math, mathOptions),
    },
  ],
});

window.renderAnswerInto = function renderAnswerInto(destination, markdown, plainText) {
  if (!markdown) {
    destination.textContent = plainText || 'Your answer will appear here.';
    return;
  }
  try {
    const html = marked.parse(markdown);
    destination.innerHTML = DOMPurify.sanitize(html, {
      FORBID_TAGS: ['img', 'iframe', 'object', 'embed', 'form', 'style'],
    });
  } catch {
    destination.textContent = plainText || markdown;
  }
};

window.renderAnswer = function renderAnswer(markdown, plainText) {
  window.renderAnswerInto(document.getElementById('response'), markdown, plainText);
};
