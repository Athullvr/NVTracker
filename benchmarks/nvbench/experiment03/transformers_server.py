"""Experimental local Transformers server; counters share its instrumentation path."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

MODEL = '/home/athulvr/.cache/huggingface/hub/models--Qwen--Qwen2.5-0.5B-Instruct/snapshots/7ae557604adf67be50417f59c2c2f167def9a775'
tokenizer = AutoTokenizer.from_pretrained(MODEL, local_files_only=True)
model = AutoModelForCausalLM.from_pretrained(MODEL, local_files_only=True, dtype=torch.float16).to('cuda').eval()
counts = {'completed': 0, 'prompt_tokens': 0, 'output_tokens': 0}
lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, value, content_type):
        payload = value.encode()
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path == '/health':
            self.reply(200, 'ok', 'text/plain')
        elif self.path == '/metrics':
            with lock:
                body = ''.join(f'nvbench_{k}_total{{model="qwen2.5-0.5b",deployment="local"}} {v}\n' for k, v in counts.items())
            self.reply(200, body, 'text/plain')
        else:
            self.reply(404, 'not found', 'text/plain')

    def do_POST(self):
        if self.path != '/generate':
            self.reply(404, 'not found', 'text/plain')
            return
        try:
            payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            text = payload['text']
            max_new = int(payload['sampling_params']['max_new_tokens'])
            inputs = tokenizer(text, return_tensors='pt').to('cuda')
            with torch.inference_mode():
                output = model.generate(**inputs, max_new_tokens=max_new, do_sample=False, pad_token_id=tokenizer.eos_token_id)
            prompt = inputs['input_ids'].shape[1]
            generated = output.shape[1] - prompt
            with lock:
                counts['completed'] += 1
                counts['prompt_tokens'] += prompt
                counts['output_tokens'] += generated
            result = {'text': tokenizer.decode(output[0, prompt:], skip_special_tokens=True),
                      'meta_info': {'prompt_tokens': prompt, 'completion_tokens': generated, 'cached_tokens': None}}
            self.reply(200, json.dumps(result), 'application/json')
        except (KeyError, ValueError, TypeError) as exc:
            self.reply(400, json.dumps({'error': str(exc)}), 'application/json')


if __name__ == '__main__':
    HTTPServer(('127.0.0.1', 19080), Handler).serve_forever()
