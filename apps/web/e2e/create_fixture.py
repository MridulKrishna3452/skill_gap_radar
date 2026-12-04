from pathlib import Path
import pymupdf

output = Path(__file__).parent / "fixtures" / "synthetic-resume.pdf"
output.parent.mkdir(parents=True, exist_ok=True)
doc = pymupdf.open()
page = doc.new_page()
page.insert_text((72, 72), "JAMIE EXAMPLE", fontsize=18, fontname="helv")
page.insert_text((72, 112), "SUMMARY", fontsize=12, fontname="hebo")
page.insert_text((72, 132), "Early career data engineer interested in reliable systems.", fontsize=10, fontname="helv")
page.insert_text((72, 172), "EXPERIENCE", fontsize=12, fontname="hebo")
page.insert_text((72, 192), "Built ETL pipelines with Python.", fontsize=10, fontname="helv")
page.insert_text((72, 222), "PROJECTS", fontsize=12, fontname="hebo")
page.insert_text((72, 242), "Queried inventory data using SQL.", fontsize=10, fontname="helv")
page.insert_text((72, 272), "Deployed a demo service with Kubernetes.", fontsize=10, fontname="helv")
doc.save(output)
print(f"Wrote synthetic fixture: {output}")
