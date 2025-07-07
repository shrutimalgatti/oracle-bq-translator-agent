import os
from google.cloud import storage
import uuid
from google.cloud import bigquery_migration_v2
from google.api_core.exceptions import GoogleAPIError
from datetime import datetime, timezone
from google.cloud import storage
from google.cloud import bigquery
import vertexai
from urllib.parse import urlparse
from vertexai.generative_models import GenerativeModel, Part
from google.adk.tools import FunctionTool
from dotenv import load_dotenv
import os
load_dotenv()
import time
import traceback

def find_error_gcs_files(bucket_name, file_prefix=None):
    """
    Reads files from a Google Cloud Storage bucket, checks if they contain
    a specific word, and prints the filename if the word is found.

    Args:
        bucket_name (str): The name of your GCS bucket.
        search_word (str): The word to search for within the file content.
        file_prefix (str, optional): A prefix to filter files. Only files
                                     starting with this prefix will be checked.
                                     Defaults to None (checks all files).
    """
    try:
        search_word="ERROR_UNIMPLEMENTED"
        # Initialize a client for Google Cloud Storage
        storage_client = storage.Client()
        bucket = storage_client.bucket(bucket_name)

        print(f"Searching for '{search_word}' in files in bucket: '{bucket_name}'...")

        # List all blobs (files) in the specified bucket, optionally filtered by prefix
        blobs = bucket.list_blobs(prefix=file_prefix)
        found_in_any_file = False

        for blob in blobs:
            # Skip directories if they appear in the listing (blobs will have name ending with '/')
            if blob.name.endswith('/'):
                continue

            print(f"  Checking file: {blob.name}")
            try:
                # Download the blob content as a string
                # Ensure the file is text-based. For binary files, this might cause issues.
                file_content = blob.download_as_text()

                # Check if the search word is in the file content
                if search_word in file_content:
                    print(f"    FOUND '{search_word}' in file: {blob.name}")
                    found_in_any_file = True

            except Exception as e:
                print(f"    Error reading file {blob.name}: {e}")
                # Continue to the next file even if one fails

        if not found_in_any_file:
            print(f"'{search_word}' was not found in any processed file in '{bucket_name}'.")

    except Exception as e:
        print(f"An error occurred: {e}")
        print("Please ensure you have authenticated to Google Cloud (e.g., 'gcloud auth application-default login')")
        print("and that the service account/user has 'Storage Object Viewer' role on the bucket.")

#Wrap python function as function tool
check_error_files_tool = FunctionTool(find_error_gcs_files)