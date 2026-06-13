import json, urllib.request, time
job_id = '14eddeea-df8b-4b5a-9801-ac864f0e7148'
print('Polling Job ' + job_id + ' (fallback model running)...')

for _ in range(60):
    try:
        req = urllib.request.urlopen('http://localhost:8000/api/v1/discharge-summary/jobs/' + job_id + '/status', timeout=10)
        status = json.loads(req.read())
        print('Status:', status['status'])
        if status['status'] in ('complete', 'failed'):
            break
    except Exception as e:
        pass
    time.sleep(5)

print('\nFetching result...')
try:
    req = urllib.request.urlopen('http://localhost:8000/api/v1/discharge-summary/jobs/' + job_id + '/result', timeout=20)
    result = json.loads(req.read())
    
    sd  = result.get('structured_data', {})
    val = result.get('validation', {})
    meta = result.get('meta', {})

    print('\n====== STRUCTURED DISCHARGE SUMMARY ======')
    fields = ['patient_name','patient_id','hospital_name','doctor_name',
              'admission_date','discharge_date','diagnosis','procedures',
              'medications','lab_summary','treatment_summary','hospital_course',
              'discharge_condition','follow_up_instructions','dietary_recommendations']
    for k in fields:
        print('  ' + k + ': ' + str(sd.get(k, 'NOT_FOUND')))
    
    print('\n====== VALIDATION ======')
    print('  confidence_score:', val.get('confidence_score'))
    print('  requires_review :', val.get('requires_review'))
    for c in val.get('conflicts', []):
        print('  CONFLICT [' + c.get('severity', '') + '] ' + c.get('rule', '') + ': ' + c.get('message', ''))
    for w in val.get('warnings', []):
        print('  WARNING  [' + w.get('severity', '') + '] ' + w.get('rule', '') + ': ' + w.get('message', ''))

except Exception as e:
    print('Failed to fetch final result:', e)
