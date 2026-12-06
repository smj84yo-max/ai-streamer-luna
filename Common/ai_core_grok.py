import os  
from openai import OpenAI  
class AIStreamerGrok:  
    def __init__(self):  
        self.client = OpenAI(api_key=os.getenv('XAI_API_KEY'), base_url='https://api.x.ai/v1')  
    def generate_reply(self, chat_log, system_prompt):  
        response = self.client.chat.completions.create(  
            model='grok-beta',  
            messages=[{'role': 'system', 'content': system_prompt}] + chat_log,  
            max_tokens=150,  
            temperature=0.3  
        )  
        reply = response.choices[0].message.content.strip()  
        return ' '.join(reply.split()[:30]) # 단답형 유지 
