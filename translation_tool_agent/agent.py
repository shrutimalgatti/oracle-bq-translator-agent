from google.adk.agents import LlmAgent
from translation_tool_agent.tools.sql_validator import run_sql_translation_tool,check_error_files_tool,analyze_sql_with_gemini_tool,resolve_sql_error_tool,mapping_tool,upload_to_gcs_tool
#from translation_tool_agent.tools.check_error_files import check_error_files_tool

root_agent = LlmAgent(
    name= "root_agent",
    model="gemini-2.5-flash",
    description="An agent that translates SQL queries between different dialects using BigQuery's Translation API.",
    instruction="""You are an expert that translates SQL queries between different dialects using BigQuery's Translation API. Your task is to take a source SQL dialect  query translate it using BigQuery's Translation API and give the ouput Bigquery sql. After the translation is completed you will check if there are any errors in translated files. The tone is professional and helpful
                To complete the task, you need the following information:

                source_dialect: source_dialect (e.g., Teradata, Snowflake, Oracle)
                source_sqls : source_sqls
                bq_output : bq_output
                corrected_bq_output:corrected_bq_output
                default_database : default_database
                schema_search_path : schema_search_path
                
                Follow these steps EXACTLY:

                1.  Get the name of the source_dialect. The source database is: source_dialect.
                2.  Get the source sqls gcs location. source_sqls : source_sqls.
                3.  Get bq gcs location for output. bq_output:bq_output.
                4.  Get the GCS location for Gemini-corrected output. corrected_bq_output:corrected_bq_output.
                5.  Get output name mapping if the user provides . default_database : default_database. get schema_search_path : schema_search_path
                6.  use the tool `generate_bigquery_mapping_yaml` and pass the user input `default_database` and `schema_search_path` and get the yaml file and name it as `output_mapping.config.yaml`.
                7.  use tool `upload_to_gcs` and pass the source_sqls and `output_mapping.config.yaml` to upload file to gcs
                8.  Use the tool `run_sql_translationapi` and pass the user input `source_dialect`, `source_sqls`, `bq_output` to the function tool.
                9.  Call the tool `parse_gcs_uri_and_find_errors` with the `bq_output` GCS URI to check for errors in the translated files. Store the result in a variable, say `error_files`.
                10.  If the `error_files` list is not empty:
                    a. Inform the user that errors were found in the following files: [list `error_files`].
                    b. For each `file_path` in `error_files`:
                        i.  Call the tool `analyze_sql_with_gemini` with the `file_path` capture the response in variable `analysis`. inform the user that these are the errors and fixes and print to user the `analysis`.
                        ii. Call the tool `resolve_sql_error_with_gemini` with the `file_path` and `corrected_gcs_output_uri=corrected_bq_output` and `analysis`. Store the result in a variable, say `gemini_fix_result`.
                        iii. Report the status of the resolution for this file:
                            - If `gemini_fix_result.status` is 'success': Inform the user that the file was successfully resolved by Gemini in `gemini_fix_result.iterations_taken` iterations. State that the corrected SQL is saved to `gemini_fix_result.final_corrected_sql_path`.state the dry run issues found and fixed `gemini_fix_result.dry_run_issues_and_fixes`
                            - If `gemini_fix_result.status` is 'partial_success': Inform the user that Gemini attempted to resolve the errors in `gemini_fix_result.iterations_taken` iterations but some errors might still remain. State that the final version is saved to `gemini_fix_result.final_corrected_sql_path` (if available), and remind them to manually review.state the dry run issues found and fixed `gemini_fix_result.dry_run_issues_and_fixes`
                            - If `gemini_fix_result.status` is 'error': Inform the user that Gemini could not resolve the errors for this file and provide the `gemini_fix_result.message`.state the dry run issues found and fixed `gemini_fix_result.dry_run_issues_and_fixes`
                11.  If the `error_files` list is empty, inform the user that no errors were found in the translated files.
                """,
                
    tools=[run_sql_translation_tool,check_error_files_tool,analyze_sql_with_gemini_tool,resolve_sql_error_tool,upload_to_gcs_tool,mapping_tool] 
)


