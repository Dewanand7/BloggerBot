import os
import pickle
import feedparser
import requests
import os.path
from bs4 import BeautifulSoup
from openai import OpenAI
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

# --- CONFIGURATION: CHANGE THESE VALUES ---

# 1. Get this from your Blogger dashboard URL
# THIS IS THE MOST IMPORTANT VALUE TO CHANGE
BLOG_ID = "1234567890123456789"  # <--- !! REPLACE THIS with your actual Blog ID !!

# 2. Set this to True to post as a draft, False to publish immediately
POST_AS_DRAFT = True

# 3. Add the RSS feeds you want to follow
RSS_FEED_URLS = [
    "http://feeds.arstechnica.com/arstechnica/technology-lab",
    "https://techcrunch.com/feed/",
    "https://www.wired.com/feed/rss",
    "https://www.cnet.com/rss/news/",
]

# 4. (Optional) A file to store links we've already posted
POSTED_LINKS_FILE = "posted_links.txt"

# --- END OF CONFIGURATION ---

# This is the 'scope' required to post to Blogger. Do not change.
SCOPES = ['https://www.googleapis.com/auth/blogger']

# Initialize the OpenAI client. It will automatically find
# the OPENAI_API_KEY environment variable.
try:
    openai_client = OpenAI()
except Exception as e:
    print(f"Error initializing OpenAI client: {e}")
    print("Please make sure your OPENAI_API_KEY environment variable is set.")
    openai_client = None


def get_blogger_service():
    """Authenticates with the Google Blogger API."""
    creds = None
    if os.path.exists('token.pickle'):
        with open('token.pickle', 'rb') as token:
            creds = pickle.load(token)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(
                'client_secrets.json', SCOPES)
            creds = flow.run_local_server(port=0)
        with open('token.pickle', 'wb') as token:
            pickle.dump(creds, token)

    return build('blogger', 'v3', credentials=creds)

def load_posted_links():
    """Loads the set of links that have already been posted."""
    if not os.path.exists(POSTED_LINKS_FILE):
        return set()
    with open(POSTED_LINKS_FILE, 'r') as f:
        return set(line.strip() for line in f)

def save_posted_link(link):
    """Appends a new link to our tracking file."""
    with open(POSTED_LINKS_FILE, 'a') as f:
        f.write(link + "\n")

# --- NEW FUNCTION ---
def get_full_article_text(url):
    """
    Fetches an article URL and scrapes the main text content.
    This is a "best-effort" scraper and may not work on all sites.
    """
    try:
        # Set a user-agent to pretend we're a browser
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/58.0.3029.110 Safari/537.36'
        }
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()  # Raise an error for bad responses

        soup = BeautifulSoup(response.text, 'html.parser')

        # --- Simple Scraper Logic ---
        # Try to find common article containers. This is the fragile part.
        article_body = soup.find('article')
        if not article_body:
            article_body = soup.find('div', class_='article-content')
        if not article_body:
            article_body = soup.find('div', id='main-content')
        if not article_body:
             article_body = soup.find('div', class_='post-body')
        if not article_body:
            article_body = soup.find('main')
        
        # If we can't find a good container, fall back to the whole body
        if not article_body:
            article_body = soup.body

        # Get all paragraph texts
        paragraphs = article_body.find_all('p')
        
        # Join all paragraph texts into one block
        full_text = "\n".join([p.get_text() for p in paragraphs])
        
        if len(full_text) < 500: # If text is too short, it's probably a failure
            print(f"  -> Scraping failed to find long-form content for: {url}")
            return None
            
        return full_text

    except requests.RequestException as e:
        print(f"  -> Error fetching URL {url}: {e}")
        return None
    except Exception as e:
        print(f"  -> Error parsing HTML for {url}: {e}")
        return None

# --- NEW FUNCTION ---
def summarize_text_with_gpt(text):
    """
    Sends text to OpenAI GPT-3.5-turbo and asks for a summary.
    Returns the summary as HTML.
    """
    if not openai_client:
        print("  -> OpenAI client not initialized. Skipping summary.")
        return None
        
    # We may need to truncate the text if it's too long for the API
    max_chars = 12000  # Approx 4000 tokens for gpt-3.5-turbo
    if len(text) > max_chars:
        text = text[:max_chars]
        print(f"  -> Truncating article text to {max_chars} chars for API.")

    system_prompt = "You are a helpful assistant who summarizes tech articles."
    user_prompt = f"""
    Please summarize the following tech article. 
    Focus on the key insights, technical tips, and tricks mentioned.
    Format the summary as clean, simple HTML. 
    Start with an introductory paragraph and then use <p> tags for subsequent paragraphs.
    Do NOT include a title.
    
    Article Text:
    ---
    {text}
    """

    try:
        print("  -> Sending text to GPT for summarization...")
        response = openai_client.chat.completions.create(
            model="gpt-3.5-turbo",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            temperature=0.5,
        )
        
        summary_html = response.choices[0].message.content
        return summary_html
    
    except Exception as e:
        print(f"  -> Error from OpenAI API: {e}")
        return None

def fetch_new_posts():
    """
    Fetches all RSS feeds and returns a list of new posts
    that haven't been posted before.
    """
    print("Loading links that have already been posted...")
    posted_links = load_posted_links()
    print(f"Found {len(posted_links)} previously posted links.")
    
    new_posts = []
    
    for url in RSS_FEED_URLS:
        print(f"\nFetching feed: {url}")
        feed = feedparser.parse(url)
        
        for entry in feed.entries:
            link = entry.link
            
            # Check if we have already posted this link
            if link not in posted_links:
                print(f"  -> Found new post: {entry.title}")
                new_posts.append({
                    'title': entry.title,
                    'link': entry.link,
                    'source': feed.feed.title
                })
            else:
                print(f"  -> Found old post (skipping): {entry.title}")
                break
                
    return new_posts

def post_to_blogger(service, post):
    """
    Scrapes, summarizes, and posts the article to Blogger.
    """
    
    # --- NEW LOGIC: Scrape and Summarize ---
    print(f"\nProcessing post: {post['title']}")
    
    # 1. Scrape the full article text
    article_text = get_full_article_text(post['link'])
    
    if not article_text:
        print("  -> Scraping failed. Skipping this post.")
        return # Move to the next post

    # 2. Summarize the text with GPT
    summary_html = summarize_text_with_gpt(article_text)
    
    if not summary_html:
        print("  -> Summarization failed. Skipping this post.")
        return # Move to the next post
        
    print("  -> Successfully summarized article.")
    
    # --- Build the final HTML for the blog post ---
    content = f"""
    <p><i>Here are the key insights from a great article I found:</i></p>
    
    {summary_html}
    
    <hr>
    <p>
      <b>Source:</b> <a href="{post['link']}" target="_blank">
        Read the full original article at {post['source']}
      </a>
    </p>
    """
    
    # This is the data structure the Blogger API expects
    body = {
        "kind": "blogger#post",
        "blog": {
            "id": BLOG_ID
        },
        "title": post['title'], # Use the original title
        "content": content
    }
    
    try:
        print(f"  -> Attempting to post to Blogger...")
        posts = service.posts()
        
        # --- THIS IS THE CORRECTED LINE ---
        request = posts.insert(
            blogId=BLOG_ID, 
            body=body,
            isDraft=POST_AS_DRAFT
        )
        
        result = request.execute()
        
        print(f"  -> Successfully posted! Post ID: {result['id']}")
        # If successful, save the link so we don't post it again
        save_posted_link(post['link'])
        
    except Exception as e:
        print(f"  -> Error posting to Blogger: {e}")


def main():
    """
    Main function to run the bot.
    """
    if not openai_client:
        print("Exiting: OpenAI client could not be initialized.")
        return
        
    print("--- Starting Blogger Bot (with Summarizer) ---")
    
    service = get_blogger_service()
    new_posts_to_publish = fetch_new_posts()
    
    if not new_posts_to_publish:
        print("\nNo new posts found to publish. Exiting.")
        return

    print(f"\nFound {len(new_posts_to_publish)} new posts. Starting to process...")
    
    # We reverse the list to post the oldest "new" items first
    for post in reversed(new_posts_to_publish):
        post_to_blogger(service, post)

    print("\n--- Blogger Bot finished. ---")

if __name__ == '__main__':
    main()