#!/usr/bin/env python3
"""
YouTube Channel RAG Tool
Uses Apify to scrape YouTube channel videos and Gemini API for RAG-based chat.
"""

import os
import sys
import json
import time
from pathlib import Path
from typing import List, Dict, Optional

from dotenv import load_dotenv
from apify_client import ApifyClient
import google.generativeai as genai

# Load environment variables
load_dotenv()

# Configuration
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
APIFY_API_TOKEN = os.getenv("APIFY_API_TOKEN")
TRANSCRIPTS_DIR = Path("transcripts")

# Validate environment variables
if not GEMINI_API_KEY:
    print("❌ Error: GEMINI_API_KEY not found in .env file")
    print("Please copy .env.example to .env and add your API keys")
    sys.exit(1)

if not APIFY_API_TOKEN:
    print("❌ Error: APIFY_API_TOKEN not found in .env file")
    print("Please copy .env.example to .env and add your API keys")
    sys.exit(1)

# Initialize clients
genai.configure(api_key=GEMINI_API_KEY)
apify_client = ApifyClient(APIFY_API_TOKEN)


class YouTubeRAG:
    """YouTube Channel RAG Tool"""

    def __init__(self):
        self.transcripts_dir = TRANSCRIPTS_DIR
        self.file_search_store = None
        self.uploaded_files = []

    def scrape_channel_videos(self, channel_url: str, max_videos: int) -> List[Dict]:
        """
        Scrape videos from a YouTube channel using Apify

        Args:
            channel_url: YouTube channel URL
            max_videos: Maximum number of videos to scrape

        Returns:
            List of video data dictionaries
        """
        print(f"\n🔍 Scraping channel: {channel_url}")
        print(f"📊 Fetching up to {max_videos} videos...")

        # Prepare the Actor input
        run_input = {
            "startUrls": [{"url": channel_url}],
            "maxResults": max_videos,
            "searchKeywords": "",
            "proxyConfiguration": {"useApifyProxy": True},
        }

        try:
            # Run the Actor and wait for it to finish
            print("⏳ Running Apify YouTube scraper...")
            run = apify_client.actor("streamers/youtube-scraper").call(run_input=run_input)

            # Fetch results from the run's dataset
            videos = []
            for item in apify_client.dataset(run["defaultDatasetId"]).iterate_items():
                # Extract relevant information
                video_data = {
                    "id": item.get("id", ""),
                    "title": item.get("title", "Untitled"),
                    "url": item.get("url", ""),
                    "description": item.get("description", ""),
                    "subtitles": item.get("subtitles", ""),
                    "text": item.get("text", ""),  # Some scrapers use 'text' for transcripts
                    "channelName": item.get("channelName", ""),
                    "publishedAt": item.get("publishedAt", ""),
                    "viewCount": item.get("viewCount", 0),
                }
                videos.append(video_data)

            print(f"✅ Successfully scraped {len(videos)} videos")
            return videos

        except Exception as e:
            print(f"❌ Error scraping channel: {str(e)}")
            raise

    def create_transcript_files(self, videos: List[Dict]) -> List[Path]:
        """
        Create individual transcript files for each video

        Args:
            videos: List of video data dictionaries

        Returns:
            List of created file paths
        """
        print("\n📝 Creating transcript files...")

        # Create transcripts directory if it doesn't exist
        self.transcripts_dir.mkdir(exist_ok=True)

        file_paths = []
        for i, video in enumerate(videos, 1):
            # Get transcript (try both 'subtitles' and 'text' fields)
            transcript = video.get("subtitles") or video.get("text") or "No transcript available"

            # Create a safe filename
            safe_title = "".join(c for c in video["title"] if c.isalnum() or c in (' ', '-', '_')).strip()
            safe_title = safe_title[:100]  # Limit filename length
            filename = f"{i:03d}_{safe_title}.txt"
            file_path = self.transcripts_dir / filename

            # Write transcript file
            with open(file_path, 'w', encoding='utf-8') as f:
                f.write(f"Title: {video['title']}\n")
                f.write(f"URL: {video['url']}\n")
                f.write(f"Channel: {video['channelName']}\n")
                f.write(f"Published: {video['publishedAt']}\n")
                f.write(f"Views: {video['viewCount']}\n")
                f.write(f"\nDescription:\n{video['description']}\n")
                f.write(f"\n{'='*80}\n")
                f.write(f"TRANSCRIPT:\n{'='*80}\n\n")
                f.write(transcript)

            file_paths.append(file_path)
            print(f"  ✓ Created: {filename}")

        print(f"✅ Created {len(file_paths)} transcript files")
        return file_paths

    def upload_to_gemini_file_search(self, file_paths: List[Path]) -> str:
        """
        Upload transcript files to Gemini

        Args:
            file_paths: List of file paths to upload

        Returns:
            Success status
        """
        print("\n☁️  Uploading files to Gemini...")

        try:
            # Upload files to Gemini
            uploaded_files = []
            for file_path in file_paths:
                print(f"  ⬆️  Uploading: {file_path.name}")
                uploaded_file = genai.upload_file(path=str(file_path))
                uploaded_files.append(uploaded_file)
                time.sleep(0.5)  # Rate limiting

            # Wait for files to be processed
            print("\n⏳ Waiting for files to be processed...")
            for uploaded_file in uploaded_files:
                # Poll until file is ACTIVE
                while uploaded_file.state.name == "PROCESSING":
                    time.sleep(2)
                    uploaded_file = genai.get_file(uploaded_file.name)

                if uploaded_file.state.name == "FAILED":
                    raise Exception(f"File processing failed: {uploaded_file.name}")

            self.uploaded_files = uploaded_files
            print(f"✅ All {len(uploaded_files)} files are ready!")

            return "files_uploaded"

        except Exception as e:
            print(f"❌ Error uploading to Gemini: {str(e)}")
            raise

    def chat_interface(self, channel_name: str):
        """
        Interactive chat interface for querying video transcripts

        Args:
            channel_name: Name of the YouTube channel
        """
        print("\n" + "="*80)
        print(f"💬 Chat Interface - {channel_name}")
        print("="*80)
        print("Ask questions about the video transcripts!")
        print("Type 'quit' or 'exit' to end the conversation\n")

        # Create model - use gemini-1.5-pro or gemini-1.5-flash for file support
        model = genai.GenerativeModel(model_name="gemini-1.5-flash")

        # Build initial message with all uploaded files
        initial_parts = [f"I've uploaded {len(self.uploaded_files)} video transcripts from the YouTube channel '{channel_name}'. Please help me answer questions about these videos."]

        # Add all uploaded files to the initial message
        initial_parts.extend(self.uploaded_files)

        # Start chat session with files in initial context
        chat = model.start_chat(
            history=[
                {
                    "role": "user",
                    "parts": initial_parts
                },
                {
                    "role": "model",
                    "parts": [
                        f"I've received and processed the transcripts from {len(self.uploaded_files)} videos from the channel '{channel_name}'. I'm ready to answer your questions about the content! What would you like to know?"
                    ]
                }
            ]
        )

        # Chat loop
        while True:
            try:
                user_input = input("\n🧑 You: ").strip()

                if user_input.lower() in ['quit', 'exit', 'q']:
                    print("\n👋 Goodbye!")
                    break

                if not user_input:
                    continue

                print("\n🤖 Assistant: ", end="", flush=True)

                # Send message and stream response
                response = chat.send_message(user_input, stream=True)

                for chunk in response:
                    if chunk.text:
                        print(chunk.text, end="", flush=True)

                print()  # New line after response

            except KeyboardInterrupt:
                print("\n\n👋 Goodbye!")
                break
            except Exception as e:
                print(f"\n❌ Error: {str(e)}")

    def run(self):
        """Main execution flow"""
        print("="*80)
        print("🎥 YouTube Channel RAG Tool")
        print("="*80)

        # Get user input
        channel_url = input("\n📺 Enter YouTube channel URL: ").strip()
        if not channel_url:
            print("❌ Channel URL is required")
            return

        try:
            max_videos = int(input("🔢 How many videos to process (newest first): ").strip())
            if max_videos <= 0:
                print("❌ Please enter a positive number")
                return
        except ValueError:
            print("❌ Please enter a valid number")
            return

        try:
            # Step 1: Scrape videos
            videos = self.scrape_channel_videos(channel_url, max_videos)

            if not videos:
                print("❌ No videos found")
                return

            # Step 2: Create transcript files
            file_paths = self.create_transcript_files(videos)

            # Step 3: Upload to Gemini File Search
            self.upload_to_gemini_file_search(file_paths)

            # Step 4: Start chat interface
            channel_name = videos[0].get("channelName", "Unknown Channel")
            self.chat_interface(channel_name)

        except Exception as e:
            print(f"\n❌ An error occurred: {str(e)}")
            import traceback
            traceback.print_exc()


def main():
    """Entry point"""
    rag_tool = YouTubeRAG()
    rag_tool.run()


if __name__ == "__main__":
    main()
