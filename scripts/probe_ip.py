"""One-off: what outbound IP does this runner have? Run 3x in a row to see if it's stable or rotates per job."""
import requests
print(requests.get("https://api.ipify.org?format=json", timeout=10).text)
