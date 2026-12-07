const answer = document.getElementById('answer');
if (answer && window.renderAnswerInto) {
  const markdown = answer.textContent;
  window.renderAnswerInto(answer, markdown, markdown);
  answer.dataset.rendered = 'true';
}
