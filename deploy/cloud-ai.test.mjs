import assert from 'node:assert/strict';
import { test } from 'node:test';
import { answerImage, bytesBase64, imageBytes, responseText } from './cloud-ai.mjs';

const JPEG = '/9j/2Q==';

test('cloud image answer sends vision input without exposing the key', async () => {
  let called = false;
  const answer = await answerImage({ OPENAI_API_KEY: 'test-secret', OPENAI_MODEL: 'gpt-5.4' }, JPEG,
    'Read the question', async (url, options) => {
      called = true;
      assert.equal(url, 'https://api.openai.com/v1/responses');
      assert.equal(options.headers.Authorization, 'Bearer test-secret');
      const body = JSON.parse(options.body);
      assert.equal(body.model, 'gpt-5.4');
      assert.equal(body.store, false);
      assert.match(body.input[0].content[0].text, /Read the question/);
      assert.equal(body.input[0].content[1].image_url, `data:image/jpeg;base64,${JPEG}`);
      return Response.json({ output: [{ type: 'message', content: [{ type: 'output_text', text: 'The answer' }] }] });
    });
  assert.equal(called, true);
  assert.equal(answer, 'The answer');
});

test('cloud errors do not forward upstream response text', async () => {
  await assert.rejects(answerImage({ OPENAI_API_KEY: 'test-secret' }, JPEG, '',
    async () => new Response('private upstream content', { status: 401 })),
  error => error.message === 'Cloud AI key is invalid or lacks model access.');
});

test('image validation and response extraction', () => {
  assert.equal(bytesBase64(imageBytes(JPEG)), JPEG);
  assert.throws(() => imageBytes('AAAA'), /JPEG, PNG, or WebP/);
  assert.equal(responseText({ output: [{ type: 'reasoning' }, { type: 'message', content: [
    { type: 'output_text', text: 'Part one' }, { type: 'output_text', text: 'Part two' },
  ] }] }), 'Part one\nPart two');
});
