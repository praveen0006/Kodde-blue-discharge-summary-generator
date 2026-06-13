import json, urllib.request, time

job_id = '93d99cce-3143-456e-8902-98d3ae6c21df'
print('Polling job', job_id)

final_status = None
for attempt in range(120):
    time.sleep(3)
    try:
        url = 'http://localhost:8000/api/v1/discharge-summary/jobs/' + job_id + '/status'
        with urllib.request.urlopen(url, timeout=10) as r:
            status = json.loads(r.read())
            elapsed = (attempt + 1) * 3
            s = status['status']
            print('[' + str(elapsed).rjust(3) + 's] status=' + s)
            if s in ('complete', 'failed'):
                final_status = s
                break
    except Exception as e:
        print('Poll error:', e)

print('\nFetching full result...')
try:
    url = 'http://localhost:8000/api/v1/discharge-summary/jobs/' + job_id + '/result'
    with urllib.request.urlopen(url, timeout=15) as r:
        result = json.loads(r.read())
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
        print('\n  narrative: ' + str(sd.get('generated_discharge_summary', '')))

        print('\n====== VALIDATION ======')
        print('  confidence_score:', val.get('confidence_score'))
        print('  requires_review :', val.get('requires_review'))
        for c in val.get('conflicts', []):
            print('  CONFLICT [' + c['severity'] + '] ' + c['rule'] + ': ' + c['message'])
        for w in val.get('warnings', []):
            print('  WARNING  [' + w['severity'] + '] ' + w['rule'] + ': ' + w['message'])

        print('\n====== META ======')
        print('  model           :', meta.get('model_used'))
        print('  processing_time :', str(meta.get('processing_time_ms')) + ' ms')
        print('  scispacy_used   :', meta.get('scispacy_used'))
        print('  docs_processed  :', meta.get('documents_processed'))

        # Save full JSON
        with open('z615_result.json', 'w', encoding='utf-8') as f:
            json.dump(result, f, indent=2)
        print('\nFull result saved to z615_result.json')

except Exception as e:
    print('Result fetch error:', e)
