import uuid
from google.cloud import bigquery_migration_v2
from google.api_core.exceptions import GoogleAPIError
from datetime import datetime, timezone
from google.cloud import storage
from google.cloud import bigquery
import vertexai
from urllib.parse import urlparse
from vertexai.generative_models import GenerativeModel, GenerationConfig
from google.adk.tools import FunctionTool
from dotenv import load_dotenv
import os
load_dotenv()
import time
import traceback
import yaml


#source_gcs_uri = "gs://test-adk-translate/"
#target_gcs_uri = "gs://test-adk-translate/Bigquery/"

def run_sql_translationapi(
    source_dialect_name: str, 
    gcs_input_path: str, 
    gcs_output_path: str
) -> None:
    
    """
    Creates and initiates a batch SQL translation workflow.

    Args:
        
        project_id: Your Google Cloud Project ID.
        location: The region for the translation job.
        source_gcs_uri: GCS path to the directory containing source SQL files.
        target_gcs_uri: GCS path to the directory where translated SQL files will be saved.
        source_dialect: The SQL dialect of the input files (e.g., "TERADATA").
    """

    
    GCP_PROJECT_ID = os.environ.get("GCP_PROJECT")
    GCP_LOCATION = os.environ.get("GCP_LOCATION")
    BIGQUERY_TRANSLATION_LOCATION = "us-central1"
    #project_id="shruti-capstone"

    parent = f"projects/{GCP_PROJECT_ID}/locations/{BIGQUERY_TRANSLATION_LOCATION}"

    # Construct a BigQuery Migration client object.
    client = bigquery_migration_v2.MigrationServiceClient()

    # Set the source dialect to Teradata SQL.
    source_dialect_enum="Oracle"
    source_dialect = bigquery_migration_v2.Dialect()
    if source_dialect_enum == "Teradata":
        source_dialect = bigquery_migration_v2.Dialect(teradata_dialect=bigquery_migration_v2.TeradataDialect(mode=bigquery_migration_v2.TeradataDialect.Mode.SQL))
    elif source_dialect_enum == "Oracle":
        source_dialect = bigquery_migration_v2.Dialect(oracle_dialect=bigquery_migration_v2.OracleDialect())
    
    #source_dialect.teradata_dialect = bigquery_migration_v2.TeradataDialect(
    #    mode=bigquery_migration_v2.TeradataDialect.Mode.SQL
    #)

    # Set the target dialect to BigQuery dialect.
    target_dialect = bigquery_migration_v2.Dialect()
    target_dialect.bigquery_dialect = bigquery_migration_v2.BigQueryDialect()

    # Prepare the config proto.
    translation_config = bigquery_migration_v2.TranslationConfigDetails(
        gcs_source_path=gcs_input_path,
        gcs_target_path=gcs_output_path,
        source_dialect=source_dialect,
        target_dialect=target_dialect
    )

    # Prepare the task.
    migration_task = bigquery_migration_v2.MigrationTask(
        type_=f"Translation_{source_dialect_enum.replace(' ', '')}2BQ", translation_config_details=translation_config
    )

    # Prepare the workflow.
    workflow = bigquery_migration_v2.MigrationWorkflow(
        display_name=f"SQL_Translation_Workflow_from_{source_dialect}"
    )

    workflow.tasks["translation-task"] = migration_task  # type: ignore
    
    try:

        # Prepare the API request to create a migration workflow.
        request = bigquery_migration_v2.CreateMigrationWorkflowRequest(
            parent=parent,
            migration_workflow=workflow
        )

        response = client.create_migration_workflow(request=request,timeout=300.0)
    except GoogleAPIError as e:
        traceback.print_exc()
        print(e)
        
        return f"Google Cloud API Error during translation: {e}"
    except Exception as e:
        traceback.print_exc()
        print(e)
        return f"An unexpected error occurred during translation: {e}"

def find_error_gcs_files(bucket_name, file_prefix=None)  -> list :
    """
    Reads files from a Google Cloud Storage bucket, checks if they contain
    a specific word, and returns a list of filenames where the word was found.

    Args:
        bucket_name (str): The name of your GCS bucket.
        file_prefix (str, optional): A prefix to filter files.

    Returns:
        list: A list of full GCS paths (e.g., gs://bucket/path/file.sql) for files
              that contain the 'ERROR_UNIMPLEMENTED' keyword. Returns an empty list
              if no errors are found or if an error occurs during processing.
    """
    error_files = []
    try:
        search_word = "ERROR_UNIMPLEMENTED"
        storage_client = storage.Client()
        bucket = storage_client.bucket(bucket_name)

        print(f"Searching for '{search_word}' in files in bucket: '{bucket_name}'...")

        blobs = bucket.list_blobs(prefix=file_prefix)

        for blob in blobs:
            if blob.name.endswith('/'):
                continue

            print(f"  Checking file: {blob.name}")
            try:
                file_content = blob.download_as_text()
                if search_word in file_content:
                    error_files.append(f"gs://{bucket_name}/{blob.name}")
                    print(f"    FOUND '{search_word}' in file: {blob.name}")
                    print(error_files)
            except Exception as e:
                print(f"    Error reading file {blob.name}: {e}")

        if not error_files:
            print(f"'{search_word}' was not found in any processed file in '{bucket_name}'.")

    except Exception as e:
        print(f"An error occurred: {e}")
        print("Please ensure you have authenticated to Google Cloud (e.g., 'gcloud auth application-default login')")
        print("and that the service account/user has 'Storage Object Viewer' role on the bucket.")
    
    return error_files

def parse_gcs_uri_and_find_errors(gcs_uri: str):
    """
    Parses a GCS URI to extract bucket name and prefix, then calls find_error_gcs_files.
    Returns the list of error files.
    """
    parsed_uri = urlparse(gcs_uri)
    if parsed_uri.scheme != "gs":
        print(f"Invalid GCS URI scheme: {gcs_uri}. Expected 'gs://'.")
        return [] # Return an empty list for invalid URI

    bucket_name = parsed_uri.netloc
    file_prefix = parsed_uri.path.lstrip('/')
    
    return find_error_gcs_files(bucket_name, file_prefix)




def parse_gcs_uri_and_find_errors(gcs_uri: str) -> dict: 
    parsed_uri = urlparse(gcs_uri)
    if parsed_uri.scheme != "gs":
        print(f"Invalid GCS URI scheme: {gcs_uri}. Expected 'gs://'.")
        return {"error_files": []} 

    bucket_name = parsed_uri.netloc
    file_prefix = parsed_uri.path.lstrip('/')
    
    found_errors = find_error_gcs_files(bucket_name, file_prefix)
    return {"error_files": found_errors}


def analyze_sql_with_gemini(gcs_file_path: str):
    """
    Sends SQL content to the Gemini API for error analysis and BigQuery equivalent suggestions.

    Args:
        sql_content (str): The SQL code to analyze.

    Returns:
        dict: A dictionary containing either the analysis result ('analysis')
              or an error message ('error').
    """
    storage_client = storage.Client()
    parsed_uri = urlparse(gcs_file_path)
    
    if parsed_uri.scheme != "gs":
        return {
            "original_file": gcs_file_path,
            "final_corrected_sql_path": None, 
            "iterations_taken": 0,
            "status": "error",
            "message": f"Invalid GCS URI scheme: {gcs_file_path}. Expected 'gs://'."
        }

    bucket_name = parsed_uri.netloc
    blob_name = parsed_uri.path.lstrip('/')
    
    
    
    bucket = storage_client.bucket(bucket_name)
    blob = bucket.blob(blob_name)
    sql_content = blob.download_as_text()
    
    model = GenerativeModel("gemini-2.5-flash")
    
    prompt_text = f"""
    The following SQL code has been translated from Oracle to Google BigQuery.
    The translation process introduced some placeholder functions and potential BigQuery incompatibility issues.

    Your task is to:
    1.  **Identify specific errors or incompatible constructs** from the Oracle to BigQuery translation.
        Pay close attention to the following common issues:
        * `ERROR_UNIMPLEMENTED`: These are direct placeholders for Oracle features that were not automatically translated to BigQuery. 
        *  For array-clearing, BigQuery typically re-initializes an array to an empty one.
        * `ERROR_COMPILEFAILED`: These often indicate a failure in translating Oracle's sql. 
        *  In BigQuery, oracles `MEMBER OF` clause for checking array membership is usually replaced with `value IN UNNEST(array_variable)` or `EXISTS(SELECT 1 FROM UNNEST(array_variable) WHERE element = 'value')`.
        * `bqutil.fn.cw_regexp_substr_4`: This is very likely a custom or internal UDF that needs replacement with standard BigQuery functions like `REGEXP_EXTRACT` or `SPLIT` followed by `UNNEST` for string parsing.
        * `DUAL` table: BigQuery does not use a `DUAL` table like Oracle. Simple single-row selections can often be done directly without a `FROM` clause or by using `FROM UNNEST([1])`.
        * `@@error.message`: BigQuery handles error messages within `EXCEPTION WHEN ERROR` blocks, but the specific syntax for accessing the error message might need confirmation (`@@error.message` is not a standard BigQuery system variable). It typically is available directly within the `EXCEPTION WHEN ERROR` block.
        *  Oracle-specific date/time functions or string manipulations that might not be idiomatic BigQuery or could be simplified.
        * `CROSS JOIN` without an explicit `ON` clause: While sometimes valid, it's worth checking if these were intended to be `INNER JOIN`s with implicit conditions from Oracle.
        * `parse_datetime('%Y-%m-%d', V_DATE_VAR) <= datetime_trunc(current_datetime(), DAY)`: Confirm date formatting and function usage.
        *  `LET` is specific keyword in oracle . there is no such keyword in bigquery replace it with needed eqvuivalent in bigquery
        *  while create parent procedure or actual procedure add `OPTIONS(strict_mode=false)`

    2.  For each identified issue, provide a **clear and concise explanation** of why it's an error or incompatible in BigQuery.
    3.  Structure your response as a Markdown-formatted list of issues, with each issue having:
        * A clear heading for the issue.
        * **Explanation:** short reason for the incompatibility/error and how it can be fixed in bigquery keep it short.

    Here is the SQL code to analyze:

    ```sql
    {sql_content}
    ```
    """

    try:
        
        response = model.generate_content(prompt_text)
        analysis=response.text
        return analysis
        
    except Exception as e:
        return {"error": f"Error calling Gemini API: {e}"}



def resolve_sql_error_with_gemini(
    gcs_file_path: str,
    corrected_gcs_output_uri: str,
    initial_analysis: str, # New parameter for initial analysis
    max_iterations: int = 5
) -> dict:
    """
    Fetches the content of a SQL file from GCS, iteratively resolves BigQuery dry run errors
    using Gemini. The first iteration can be guided by an initial analysis.
    Optionally saves the corrected SQL to a specified GCS location.

    Args:
        gcs_file_path (str): The full GCS path to the SQL file with errors.
        corrected_gcs_output_uri (str): The GCS URI (e.g., 'gs://corrected-sql-bucket/')
                                          where the corrected SQL should be saved.
        project_id (str): Your Google Cloud Project ID for BigQuery dry runs.
        initial_analysis (str, optional): An initial analysis string from analyze_sql_with_gemini
                                          to guide the first correction attempt. Defaults to None.
        max_iterations (int): The maximum number of times to iterate with Gemini.

    Returns:
        dict: A dictionary containing:
              - 'original_file': The GCS path of the original file.
              - 'final_corrected_sql_path': The GCS path where the corrected SQL was saved (if applicable).
              - 'iterations_taken': Number of iterations used.
              - 'status': 'success', 'partial_success', or 'error'.
              - 'message': A descriptive message.
              - 'dry_run_issues_and_fixes': A list of dictionaries, each detailing a dry run error
                                            and the subsequent fix applied by Gemini.
    """
    storage_client = storage.Client()
    parsed_uri = urlparse(gcs_file_path)
    GCP_PROJECT_ID = os.environ.get("GCP_PROJECT")

    if parsed_uri.scheme != "gs":
        return {
            "original_file": gcs_file_path,
            "final_corrected_sql_path": None,
            "iterations_taken": 0,
            "status": "error",
            "message": f"Invalid GCS URI scheme: {gcs_file_path}. Expected 'gs://'.",
            "dry_run_issues_and_fixes": []
        }

    bucket_name = parsed_uri.netloc
    blob_name = parsed_uri.path.lstrip('/')
    corrected_sql_gcs_path = None
    total_iterations_taken = 0
    dry_run_issues_and_fixes = [] # To store the history of issues and fixes

    try:
        current_sql_content = get_sql_content_from_gcs(gcs_file_path)
        print(f"Downloaded SQL content from {gcs_file_path} ({len(current_sql_content.splitlines())} lines).")

        model = GenerativeModel("gemini-2.5-flash")

        iteration_count = 0
        current_error_message = "" # To store the latest dry run error

        while iteration_count < max_iterations:
            iteration_count += 1
            total_iterations_taken = iteration_count
            print(f"--- Iteration {iteration_count} for {gcs_file_path} ---")

            prompt_parts = []
            prompt_parts.append(f"""
            You are an expert BigQuery SQL translator and debugger. Your goal is to fix SQL queries that have BigQuery syntax or compilation errors.
            """)

            if iteration_count == 1 and initial_analysis:
                # For the first iteration, use the initial analysis
                print("Guiding first correction with initial analysis.")
                prompt_parts.append(f"""
                I have already performed an initial analysis of this SQL code. Here is a summary of identified issues and suggested fixes from that analysis:

                {initial_analysis}

                Please use this analysis as a primary guide to perform targeted corrections.
                """)
            elif current_error_message:
                # For subsequent iterations, use the specific dry run error
                print(f"Guiding correction with BigQuery dry run error: {current_error_message[:100]}...") # Print first 100 chars
                prompt_parts.append(f"""
                I have attempted to run the previous version of this SQL query in BigQuery, and it failed the dry run with the following error message:

                ```
                {current_error_message}
                ```

                Please analyze the provided SQL query and this *specific* error message. Your primary goal for this iteration is to resolve the error indicated by the BigQuery dry run.
                """)

            prompt_parts.append(f"""
            **CRITICAL INSTRUCTION: Your response MUST contain the COMPLETE AND ENTIRE SQL query.** DO NOT OMIT, SHORTEN, OR TRUNCATE ANY PART of the query. The output must be a fully functional and complete BigQuery SQL script. If no changes are needed (which should not be the case if there's an error), return the original SQL query EXACTLY as provided.

            Current SQL to review and fix:
            ```sql
            {current_sql_content}
            ```

            Provide ONLY the corrected BigQuery SQL query in a markdown code block (```sql...```). Ensure the code block is correctly formed and contains the entire, complete SQL.
            """)

            prompt = "\n".join(prompt_parts)

            print(f"Sending SQL and prompt to Gemini (Iteration {iteration_count})...")
            response = model.generate_content(prompt)

            corrected_sql_from_gemini = ""
            if response.text:
                if "```sql" in response.text:
                    corrected_sql_from_gemini = response.text.split("```sql")[1].split("```")[0].strip()
                else:
                    corrected_sql_from_gemini = response.text.strip()

            if not corrected_sql_from_gemini:
                print(f"Gemini did not provide a clear SQL correction in iteration {iteration_count}. Exiting.")
                break

            original_lines = len(current_sql_content.splitlines())
            corrected_lines = len(corrected_sql_from_gemini.splitlines())
            if corrected_lines < original_lines * 0.8 and corrected_lines > 0:
                print(f"WARNING: Corrected SQL is significantly shorter (lines: {corrected_lines}) than original (lines: {original_lines}) in iteration {iteration_count}. Possible truncation.")
                # Decide if you want to stop here or continue despite potential truncation
                # For this scenario, let's continue but log it.
                # If you wish to stop, uncomment `break`
                # break

            # Store the current error and the SQL content *before* this iteration's fix
            # This is important for reporting what was fixed
            previous_sql_content = current_sql_content
            current_sql_content = corrected_sql_from_gemini # Update for the next dry run

            # 2. Perform BigQuery Dry Run on the corrected SQL
            print("Performing BigQuery dry run on the latest corrected SQL...")
            dry_run_result = dry_run_bigquery_sql(current_sql_content, GCP_PROJECT_ID)

            if dry_run_result["status"] == "success":
                print(f"BigQuery dry run successful. SQL is syntactically valid after {iteration_count} iterations.")
                # Record the successful resolution
                if current_error_message: # Only if there was an error to begin with
                    dry_run_issues_and_fixes.append({
                        "iteration": iteration_count,
                        "issue_type": "BigQuery Dry Run Error Resolved",
                        "error_message_before_fix": current_error_message,
                        "sql_before_fix_excerpt": previous_sql_content[:200], # Store a snippet
                        "sql_after_fix_excerpt": current_sql_content[:200]
                    })
                break # Exit loop if successful
            else:
                current_error_message = dry_run_result["message"]
                print(f"BigQuery dry run still failed: {current_error_message}. Will try to fix in next iteration.")
                dry_run_issues_and_fixes.append({
                    "iteration": iteration_count,
                    "issue_type": "BigQuery Dry Run Error",
                    "error_message_before_fix": current_error_message,
                    "sql_before_fix_excerpt": previous_sql_content[:200],
                    "sql_after_fix_excerpt": current_sql_content[:200]
                })

        # --- End of loop ---

        # Final check and save
        final_status = "success"
        final_message = f"SQL correction workflow completed in {total_iterations_taken} iterations."
        final_dry_run_passed = False

        # One last dry run on the final content to confirm status
        final_dry_run_check = dry_run_bigquery_sql(current_sql_content, GCP_PROJECT_ID)
        if final_dry_run_check["status"] == "success":
            final_dry_run_passed = True
            final_message += " The final SQL is syntactically valid for BigQuery."
        else:
            final_status = "partial_success"
            final_message += f" The final SQL still has BigQuery dry run errors: {final_dry_run_check['message']}"

        # Save the final (possibly partially corrected) SQL if output URI is provided
        if corrected_gcs_output_uri and current_sql_content:
            try:
                output_parsed_uri = urlparse(corrected_gcs_output_uri)
                output_bucket_name = output_parsed_uri.netloc
                original_filename = os.path.basename(blob_name)
                output_blob_name = os.path.join(output_parsed_uri.path.lstrip('/'), original_filename).replace("\\", "/")

                output_bucket = storage_client.bucket(output_bucket_name)
                output_blob = output_bucket.blob(output_blob_name)
                output_blob.upload_from_string(current_sql_content)
                corrected_sql_gcs_path = f"gs://{output_bucket_name}/{output_blob_name}"
                print(f"Final SQL saved to: {corrected_sql_gcs_path}")
            except Exception as gcs_e:
                print(f"Error saving final SQL to GCS: {gcs_e}")
                traceback.print_exc()
                final_message += f" Failed to save final SQL to GCS: {gcs_e}"
                final_status = "error" if final_status == "success" else final_status # Elevate to error if saving fails even if SQL was fixed

        return {
            "original_file": gcs_file_path,
            "final_corrected_sql_path": corrected_sql_gcs_path,
            "iterations_taken": total_iterations_taken,
            "status": final_status,
            "message": final_message,
            "dry_run_issues_and_fixes": dry_run_issues_and_fixes
        }

    except Exception as e:
        print(f"Error resolving SQL for {gcs_file_path}: {e}")
        traceback.print_exc()
        return {
            "original_file": gcs_file_path,
            "final_corrected_sql_path": None,
            "iterations_taken": 0,
            "status": "error",
            "message": f"An error occurred during overall processing: {e}",
            "dry_run_issues_and_fixes": dry_run_issues_and_fixes
        }

def resolve_sql_error_with_gemini_old(
    gcs_file_path: str, 
    corrected_gcs_output_uri: str,
    analysis : str,
    max_iterations: int = 3
) -> dict:
    """
    Fetches the content of a SQL file from GCS, sends it to the Gemini model
    to iteratively resolve multiple error types (e.g., ERROR_UNIMPLEMENTED, ERROR_COMPILEFAILED).
    Optionally saves the corrected SQL to a specified GCS location.

    Args:
        gcs_file_path (str): The full GCS path to the SQL file with errors.
        max_iterations (int): The maximum number of times to iterate with Gemini.
        corrected_gcs_output_uri (str, optional): The GCS URI (e.g., 'gs://corrected-sql-bucket/')
                                                  where the corrected SQL should be saved.
                                                  If not provided, the SQL is not saved to GCS.

    Returns:
        dict: A dictionary containing:
              - 'original_file': The GCS path of the original file.
              - 'final_corrected_sql_path': The GCS path where the corrected SQL was saved (if applicable).
              - 'iterations_taken': Number of iterations used.
              - 'status': 'success', 'partial_success', or 'error'.
              - 'message': A descriptive message.
    """
    SQL_ERROR_KEYWORDS=["ERROR_UNIMPLEMENTED", "ERROR_COMPILEFAILED"]
    storage_client = storage.Client()
    parsed_uri = urlparse(gcs_file_path)
    #analysis=analyze_sql_with_gemini.analysis
    
    if parsed_uri.scheme != "gs":
        return {
            "original_file": gcs_file_path,
            "final_corrected_sql_path": None, 
            "iterations_taken": 0,
            "status": "error",
            "message": f"Invalid GCS URI scheme: {gcs_file_path}. Expected 'gs://'."
        }

    bucket_name = parsed_uri.netloc
    blob_name = parsed_uri.path.lstrip('/')
    corrected_sql_gcs_path = None 
    total_iterations_taken = 0 
    
    try:
        bucket = storage_client.bucket(bucket_name)
        blob = bucket.blob(blob_name)
        current_sql_content = blob.download_as_text()
        print(f"Downloaded SQL content from {gcs_file_path} ({len(current_sql_content.splitlines())} lines).")

        model = GenerativeModel("gemini-2.5-flash")
        
        
        

        iteration_count = 0
        
        # Check if any of the specified errors are present initially
        def has_errors(sql_text, error_keywords):
            return any(keyword in sql_text for keyword in error_keywords)
            
        initial_errors_present = has_errors(current_sql_content, SQL_ERROR_KEYWORDS)

        while iteration_count < max_iterations:
            iteration_count += 1
            total_iterations_taken = iteration_count 
            print(f"--- Iteration {iteration_count} for {gcs_file_path} ---")

            # Dynamically list error types in the prompt for clarity
            error_list_str = ", ".join(SQL_ERROR_KEYWORDS)
            
             # Construct the prompt, including the analysis if provided
            prompt_parts = []
            prompt_parts.append(f"""
            You are an expert BigQuery SQL translator and debugger. Your goal is to fix BigQuery SQL queries that contain translation errors, specifically issues like {error_list_str} markers, or similar syntax/compilation problems.
            """)

            if analysis:
                prompt_parts.append(f"""
                I have already performed an initial analysis of this SQL code. Here is a summary of the identified issues and suggested fixes from that analysis:

                {analysis}

                Please use this analysis as a guide to perform targeted corrections. Your goal is to iteratively apply these fixes and other necessary BigQuery compatibilities until the SQL is clean.
                """)

            prompt_parts.append(f"""
            Analyze the provided SQL query. If it contains any of the identified error markers or appears to have syntax issues, suggest a corrected BigQuery SQL query that resolves these issues or provides a BigQuery-compatible alternative. If a direct translation is not possible for a specific part, include a comment explaining why.

            **CRITICAL INSTRUCTION: Your response MUST contain the COMPLETE AND ENTIRE SQL query. DO NOT OMIT, SHORTEN, OR TRUNCATE ANY PART of the query.** The output must be a fully functional and complete BigQuery SQL script. If no changes are needed, return the original SQL query EXACTLY as provided.

            Current SQL to review and fix:
            ```sql
            {current_sql_content}
            ```

            Provide ONLY the corrected BigQuery SQL query in a markdown code block (```sql...```). Ensure the code block is correctly formed and contains the entire, complete SQL.
            """)
            
            prompt = "\n".join(prompt_parts) # Join all parts to form the final prompt
            
            '''
            prompt = f"""
            You are an expert BigQuery SQL translator and debugger. Your goal is to fix BigQuery SQL queries that contain translation errors, specifically issues like {error_list_str} markers, or similar syntax/compilation problems.

            Analyze the provided SQL query. If it contains any of the identified error markers or appears to have syntax issues, suggest a corrected BigQuery SQL query that resolves these issues or provides a BigQuery-compatible alternative. If a direct translation is not possible for a specific part, include a comment explaining why.

            **CRITICAL INSTRUCTION: Your response MUST contain the COMPLETE AND ENTIRE SQL query. DO NOT OMIT, SHORTEN, OR TRUNCATE ANY PART of the query.** The output must be a fully functional and complete BigQuery SQL script. If no changes are needed, return the original SQL query EXACTLY as provided.

            Current SQL to review and fix:
            ```sql
            {current_sql_content}
            ```

            Provide ONLY the corrected BigQuery SQL query in a markdown code block (```sql...```). Ensure the code block is correctly formed and contains the entire, complete SQL.
            """
            '''
            
            print(f"Sending SQL to Gemini (Iteration {iteration_count})...")
            response = model.generate_content(prompt)
            
            corrected_sql_from_gemini = ""
            if response.text:
                if "```sql" in response.text:
                    corrected_sql_from_gemini = response.text.split("```sql")[1].split("```")[0].strip()
                else:
                    corrected_sql_from_gemini = response.text.strip()

            if not corrected_sql_from_gemini:
                print(f"Gemini did not provide a clear SQL correction in iteration {iteration_count}. Exiting.")
                break 
            
            original_lines = len(current_sql_content.splitlines())
            corrected_lines = len(corrected_sql_from_gemini.splitlines())
            if corrected_lines < original_lines * 0.8 and corrected_lines > 0: 
                print(f"WARNING: Corrected SQL is significantly shorter (lines: {corrected_lines}) than original (lines: {original_lines}) in iteration {iteration_count}. Possible truncation.")

            # Check if ANY of the error keywords are still present
            if not has_errors(corrected_sql_from_gemini, SQL_ERROR_KEYWORDS):
                print(f"All specified errors resolved by Gemini in iteration {iteration_count} for {gcs_file_path}.")
                current_sql_content = corrected_sql_from_gemini # Final successful content
                
                # Save to GCS if output URI is provided
                if corrected_gcs_output_uri:
                    try:
                        output_parsed_uri = urlparse(corrected_gcs_output_uri)
                        output_bucket_name = output_parsed_uri.netloc
                        original_filename = os.path.basename(blob_name)
                        output_blob_name = os.path.join(output_parsed_uri.path.lstrip('/'), original_filename)
                        
                        output_bucket = storage_client.bucket(output_bucket_name)
                        output_blob = output_bucket.blob(output_blob_name)
                        output_blob.upload_from_string(current_sql_content)
                        corrected_sql_gcs_path = f"gs://{output_bucket_name}/{output_blob_name}"
                        print(f"Corrected SQL saved to: {corrected_sql_gcs_path}")
                    except Exception as gcs_e:
                        print(f"Error saving corrected SQL to GCS: {gcs_e}")
                        traceback.print_exc()
                        return {
                            "original_file": gcs_file_path,
                            "final_corrected_sql_path": None,
                            "iterations_taken": total_iterations_taken,
                            "status": "partial_success", # Mark as partial because save failed
                            "message": f"Errors resolved but failed to save to GCS: {gcs_e}"
                        }
                
                return {
                    "original_file": gcs_file_path,
                    "final_corrected_sql_path": corrected_sql_gcs_path, 
                    "iterations_taken": total_iterations_taken,
                    "status": "success",
                    "message": f"All specified errors fully resolved by Gemini in {total_iterations_taken} iterations."
                }
            else:
                print(f"Errors still present after iteration {iteration_count}. Retrying...")
                current_sql_content = corrected_sql_from_gemini

        # If loop finishes and errors still exist (partial success) or original no errors
        status_after_iterations = "partial_success" if initial_errors_present and has_errors(current_sql_content, SQL_ERROR_KEYWORDS) else "success"
        message_after_iterations = f"Gemini completed {total_iterations_taken} iterations. "
        if has_errors(current_sql_content, SQL_ERROR_KEYWORDS):
            message_after_iterations += "Some specified errors may still be present in the last attempted correction (final SQL might be truncated or incomplete)."
        else:
            message_after_iterations += "No specified errors found in the final version (possibly original was clean or all resolved)."

        # Save the final (possibly partially corrected) SQL if output URI is provided
        if corrected_gcs_output_uri and current_sql_content:
            try:
                output_parsed_uri = urlparse(corrected_gcs_output_uri)
                output_bucket_name = output_parsed_uri.netloc
                original_filename = os.path.basename(blob_name)
                output_blob_name = os.path.join(output_parsed_uri.path.lstrip('/'), original_filename)
                
                output_bucket = storage_client.bucket(output_bucket_name)
                output_blob = output_bucket.blob(output_blob_name)
                output_blob.upload_from_string(current_sql_content)
                corrected_sql_gcs_path = f"gs://{output_bucket_name}/{output_blob_name}"
                print(f"Final (possibly partial) corrected SQL saved to: {corrected_sql_gcs_path}")
            except Exception as gcs_e:
                print(f"Error saving final SQL to GCS: {gcs_e}")
                traceback.print_exc()
                message_after_iterations += f" Failed to save final SQL to GCS: {gcs_e}"
                status_after_iterations = "error" # If saving fails at the end, it's an error for the saving part

        return {
            "original_file": gcs_file_path,
            "final_corrected_sql_path": corrected_sql_gcs_path, 
            "iterations_taken": total_iterations_taken,
            "status": status_after_iterations,
            "message": message_after_iterations
        }

    except Exception as e:
        print(f"Error resolving SQL for {gcs_file_path}: {e}")
        traceback.print_exc()
        return {
            "original_file": gcs_file_path,
            "final_corrected_sql_path": None,
            "iterations_taken": 0,
            "status": "error",
            "message": f"An error occurred during overall processing: {e}"
        }

GCP_PROJECT_ID = os.environ.get("GCP_PROJECT")
def generate_bigquery_mapping_yaml(default_database: str, schema_search_path: list) -> str:
    """
    Generates a YAML configuration for session defaults (defaultDatabase, schemaSearchPath).

    Args:
        default_database: The default database (BigQuery project ID) to use for the session.
        schema_search_path: A list of schemas (BigQuery dataset IDs) to be included
                            in the schema search path.

    Returns:
        A string containing the generated YAML content.
    """
    # Use default_flow_style=False for multiline YAML output for lists
    return yaml.dump({
        'type': 'environment',
        'session': {
            'defaultDatabase': default_database,
            'schemaSearchPath': schema_search_path
        }
    }, default_flow_style=False, sort_keys=False)


def upload_to_gcs(bucket_name: str, destination_blob_name: str, content: str):
    """
    Uploads a string to a Google Cloud Storage bucket.

    Args:
        bucket_name: The name of your GCS bucket (e.g., 'my-data-bucket').
        destination_blob_name: The path and filename for the object in the bucket
                               (e.g., 'config/bigquery_mapping.yaml').
        content: The string content to upload.
    """
    try:
        storage_client = storage.Client()
        bucket = storage_client.bucket(bucket_name)
        blob = bucket.blob(destination_blob_name)

        blob.upload_from_string(content, content_type='text/yaml')
        print(f"File '{destination_blob_name}' uploaded to bucket '{bucket_name}' successfully.")
    except Exception as e:
        print(f"Error uploading file to GCS: {e}")
        # Consider re-raising the exception after logging if fatal
        raise

def get_sql_content_from_gcs(gcs_uri: str) -> str:
    """
    Downloads SQL content from a Google Cloud Storage URI.
    """
    parsed_uri = urlparse(gcs_uri)
    bucket_name = parsed_uri.netloc
    blob_name = parsed_uri.path.lstrip('/')
    storage_client = storage.Client()
    bucket = storage_client.bucket(bucket_name)
    blob = bucket.blob(blob_name)
    return blob.download_as_text()


def dry_run_bigquery_sql(sql_content: str, project_id: str) -> dict:
    """
    Performs a dry run on a BigQuery SQL query to check for syntax errors.
    """
    client = bigquery.Client(project=project_id)
    job_config = bigquery.QueryJobConfig(dry_run=True, use_query_cache=False)

    try:
        query_job = client.query(sql_content, job_config=job_config)
        bytes_processed = query_job.total_bytes_processed
        return {
            "status": "success",
            "message": f"Query is syntactically valid. This query would process {bytes_processed} bytes.",
            "bytes_processed": bytes_processed
        }
    except GoogleAPIError as e:
        return {
            "status": "error",
            "message": f"BigQuery syntax error: {e.message}"
        }
    except Exception as e:
        return {
            "status": "error",
            "message": f"An unexpected error occurred during BigQuery dry run: {e}"
        }
        
#Wrap python function as function tool
mapping_tool = FunctionTool(generate_bigquery_mapping_yaml)
upload_to_gcs_tool = FunctionTool(upload_to_gcs)
run_sql_translation_tool = FunctionTool(run_sql_translationapi)
check_error_files_tool = FunctionTool(parse_gcs_uri_and_find_errors)
analyze_sql_with_gemini_tool = FunctionTool(analyze_sql_with_gemini)
resolve_sql_error_tool = FunctionTool(resolve_sql_error_with_gemini)