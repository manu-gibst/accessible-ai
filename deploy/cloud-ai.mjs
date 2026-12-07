const MAX_IMAGE_BASE64 = 14_000_000;
const DEFAULT_PROMPT = 'Answer the question or task visible in this image. If it is unclear, explain what you can see and what information is missing.';

export function imageMime(encoded) {
  if (encoded.startsWith('/9j/')) return 'image/jpeg';
  if (encoded.startsWith('iVBORw0KGgo')) return 'image/png';
  if (encoded.startsWith('UklGR')) return 'image/webp';
  throw new Error('Use a JPEG, PNG, or WebP photo.');
}

export function imageBytes(encoded) {
  if (typeof encoded !== 'string' || !encoded.length || encoded.length > MAX_IMAGE_BASE64 ||
      !/^[A-Za-z0-9+/]+={0,2}$/.test(encoded)) {
    throw new Error('Invalid or oversized photo. Use an image under 10 MB.');
  }
  imageMime(encoded);
  let binary;
  try { binary = atob(encoded); } catch { throw new Error('Invalid photo data.'); }
  if (binary.length > 10 * 1024 * 1024) throw new Error('Image exceeds 10 MB.');
  return Uint8Array.from(binary, character => character.charCodeAt(0));
}

export function bytesBase64(bytes) {
  let binary = '';
  for (let offset = 0; offset < bytes.length; offset += 8192)
    binary += String.fromCharCode(...bytes.subarray(offset, offset + 8192));
  return btoa(binary);
}

export function responseText(result) {
  return (result.output || []).filter(item => item.type === 'message')
    .flatMap(item => item.content || []).filter(item => item.type === 'output_text')
    .map(item => item.text || '').join('\n').trim();
}

export async function answerImage(env, encoded, prompt = '', request = fetch) {
  imageBytes(encoded);
  if (typeof prompt !== 'string' || prompt.length > 8000)
    throw new Error('Instructions must be text under 8,000 characters.');
  if (!env.OPENAI_API_KEY) throw new Error('Cloud AI is not configured yet.');
  const input = `${DEFAULT_PROMPT}\n\n${prompt}`;
  let response;
  try {
    response = await request('https://api.openai.com/v1/responses', {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${env.OPENAI_API_KEY}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        model: env.OPENAI_MODEL || 'gpt-5.4',
        store: false,
        max_output_tokens: 4096,
        input: [{ role: 'user', content: [
          { type: 'input_text', text: input },
          { type: 'input_image', image_url: `data:${imageMime(encoded)};base64,${encoded}`, detail: 'high' },
        ] }],
      }),
      signal: AbortSignal.timeout(120000),
    });
  } catch {
    throw new Error('Cloud AI could not be reached. Try again.');
  }
  if (response.status === 401 || response.status === 403)
    throw new Error('Cloud AI key is invalid or lacks model access.');
  if (response.status === 429) throw new Error('Cloud AI usage limit reached. Try again later.');
  if (!response.ok) throw new Error(`Cloud AI request failed (HTTP ${response.status}).`);
  let result;
  try { result = await response.json(); } catch { throw new Error('Cloud AI returned an invalid response.'); }
  const answer = responseText(result);
  if (!answer) throw new Error('Cloud AI returned no answer.');
  return answer;
}
