import os
import argparse
from pathlib import Path
from practice_area.fast_ingester import fast_ingest_pdf

def batch_ingest(root_dir: str):
    root_path = Path(root_dir)
    pdf_files = list(root_path.rglob("*.pdf"))
    
    if not pdf_files:
        print(f"No PDFs found in {root_dir}")
        return
        
    print(f"Found {len(pdf_files)} PDFs in {root_dir}.")
    
    for pdf_path in pdf_files:
        # Get absolute parts to find Subject and Class
        parts = pdf_path.parts
        subject = "Unknown"
        grade_level = "Unknown"
        
        try:
            # Find where 'PDFs' is in the path
            pdf_idx = parts.index("PDFs")
            if len(parts) > pdf_idx + 2:
                subject = parts[pdf_idx + 1]
                grade_level = parts[pdf_idx + 2]
            elif len(parts) > pdf_idx + 1:
                subject = parts[pdf_idx + 1]
        except ValueError:
            # If 'PDFs' isn't in path, fallback to assuming last 2 dirs are class/subject
            if len(parts) >= 3:
                subject = parts[-3]
                grade_level = parts[-2]
            
        print(f"\n=============================================")
        print(f"Processing: {pdf_path.name}")
        print(f"Routing -> Subject: {subject} | Grade: {grade_level}")
        print(f"=============================================")
        
        try:
            fast_ingest_pdf(
                pdf_path=str(pdf_path),
                start_page=1,
                end_page=9999,
                subject=subject,
                grade_level=grade_level
            )
        except Exception as e:
            print(f"Failed to ingest {pdf_path.name}: {e}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Batch Ingest entire PDFs directory")
    parser.add_argument("--dir", type=str, default="PDFs", help="Root directory containing PDFs")
    args = parser.parse_args()
    batch_ingest(args.dir)
